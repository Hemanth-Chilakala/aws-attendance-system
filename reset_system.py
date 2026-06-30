#!/usr/bin/env python3
"""
reset_system.py

Full reset utility for the Smart Facial Attendance System.

What it resets:
- Local SQLite database (attendance.db)
- SQLite sidecar files (attendance.db-wal / attendance.db-shm / attendance.db-journal)
- AWS Rekognition collection used by aws_face_service.py
- Local __pycache__ folders to avoid stale copied-folder bytecode

Default behavior:
- Reset BOTH the local database and the AWS Rekognition collection
- Recreate a fresh empty database
- Recreate a fresh empty Rekognition collection

Safety features:
- Interactive confirmation unless --yes is supplied
- Optional local database backup before reset

Examples:
    python reset_system.py
    python reset_system.py --yes
    python reset_system.py --db-only --yes
    python reset_system.py --aws-only --yes
    python reset_system.py --yes --no-backup
"""

from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import sys
import time
from pathlib import Path

try:
    from dotenv import load_dotenv
except Exception:  # pragma: no cover
    def load_dotenv(*args, **kwargs):
        return False

try:
    from botocore.exceptions import ClientError
except Exception:  # pragma: no cover
    ClientError = Exception

PROJECT_DIR = Path(__file__).resolve().parent
ENV_PATH = PROJECT_DIR / ".env"
DB_PATH = PROJECT_DIR / "attendance.db"
SQLITE_SIDE_FILES = [
    PROJECT_DIR / "attendance.db-wal",
    PROJECT_DIR / "attendance.db-shm",
    PROJECT_DIR / "attendance.db-journal",
]
BACKUP_DIR = PROJECT_DIR / "backups"
DEFAULT_COLLECTION_ID = "attendance-demo"


def read_collection_id() -> str:
    aws_file = PROJECT_DIR / "aws_face_service.py"
    if not aws_file.exists():
        return DEFAULT_COLLECTION_ID

    try:
        content = aws_file.read_text(encoding="utf-8")
    except Exception:
        return DEFAULT_COLLECTION_ID

    import re

    match = re.search(r"COLLECTION_ID\s*=\s*[\"']([^\"']+)[\"']", content)
    if match:
        return match.group(1)
    return DEFAULT_COLLECTION_ID


COLLECTION_ID = read_collection_id()


class ResetError(RuntimeError):
    pass


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Reset the local attendance database and/or AWS Rekognition collection."
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--db-only",
        action="store_true",
        help="Reset only the local SQLite database and cache files.",
    )
    mode.add_argument(
        "--aws-only",
        action="store_true",
        help="Reset only the AWS Rekognition collection.",
    )

    parser.add_argument(
        "--yes",
        action="store_true",
        help="Skip the interactive confirmation prompt.",
    )
    parser.add_argument(
        "--no-backup",
        action="store_true",
        help="Do not create a backup copy of attendance.db before resetting it.",
    )
    parser.add_argument(
        "--skip-pycache-clean",
        action="store_true",
        help="Do not remove local __pycache__ folders.",
    )
    return parser.parse_args()


def format_client_error(exc: Exception) -> str:
    response = getattr(exc, "response", {}) if exc else {}
    error = response.get("Error", {}) if isinstance(response, dict) else {}
    code = error.get("Code", type(exc).__name__ or "UnknownError")
    message = error.get("Message", str(exc))
    return f"{code}: {message}"


def load_environment() -> None:
    if ENV_PATH.exists():
        load_dotenv(ENV_PATH)
    else:
        load_dotenv()


def get_actions(args: argparse.Namespace) -> tuple[bool, bool]:
    reset_db = not args.aws_only
    reset_aws = not args.db_only
    return reset_db, reset_aws


def print_plan(reset_db: bool, reset_aws: bool) -> None:
    print("=" * 72)
    print("Smart Facial Attendance System Reset")
    print("=" * 72)
    print(f"Project folder : {PROJECT_DIR}")
    print(f"SQLite DB      : {DB_PATH}")
    print(f"AWS collection : {COLLECTION_ID}")
    print(f".env file      : {ENV_PATH if ENV_PATH.exists() else 'Not found (using environment vars only)'}")
    print()
    print("This reset will:")
    if reset_aws:
        print(f"  - Delete ALL indexed faces from AWS Rekognition collection '{COLLECTION_ID}'")
        print(f"  - Recreate '{COLLECTION_ID}' as a new empty collection")
    if reset_db:
        print("  - Remove all local registered persons and attendance records from SQLite")
        print("  - Recreate attendance.db with a fresh empty schema")
        print("  - Remove SQLite journal/WAL side files if present")
        print("  - Remove local __pycache__ folders to avoid stale copied-folder cache")
    print()
    print("Important:")
    print("  - Stop app.py and any camera_client / camera_client_pi processes before running this.")
    print("  - If multiple machines use the same AWS account, region, and collection name,")
    print("    resetting AWS here clears the shared face collection for all of them.")
    print()


def require_confirmation(args: argparse.Namespace) -> None:
    if args.yes:
        return

    prompt = input("Type RESET to continue, or anything else to cancel: ").strip()
    if prompt != "RESET":
        print("Reset cancelled. No changes made.")
        raise SystemExit(1)


def get_aws_client() -> tuple[object, str]:
    try:
        import boto3
    except Exception as exc:
        raise ResetError(
            "boto3 is not installed in this environment. Install the project requirements first "
            "before running an AWS reset."
        ) from exc

    access_key = os.getenv("AWS_ACCESS_KEY_ID", "").strip()
    secret_key = os.getenv("AWS_SECRET_ACCESS_KEY", "").strip()
    region = os.getenv("AWS_REGION", "us-east-1").strip() or "us-east-1"

    if not access_key or not secret_key:
        raise ResetError(
            "AWS credentials are missing. Set AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY "
            "in .env (or environment variables) before running an AWS reset."
        )

    client = boto3.client(
        "rekognition",
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name=region,
    )
    return client, region


def collection_exists(client, collection_id: str) -> bool:
    try:
        client.describe_collection(CollectionId=collection_id)
        return True
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "")
        if code == "ResourceNotFoundException":
            return False
        raise


def preflight_aws(client, collection_id: str) -> None:
    try:
        exists = collection_exists(client, collection_id)
        state = "exists" if exists else "does not exist yet"
        print(f"AWS preflight OK: collection '{collection_id}' {state}.")
    except ClientError as exc:
        raise ResetError(f"AWS preflight failed: {format_client_error(exc)}") from exc
    except Exception as exc:
        raise ResetError(f"AWS preflight failed: {exc}") from exc


def wait_for_collection_absent(client, collection_id: str, timeout_seconds: int = 30) -> None:
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        try:
            if not collection_exists(client, collection_id):
                return
        except ClientError as exc:
            raise ResetError(f"Could not confirm collection deletion: {format_client_error(exc)}") from exc
        time.sleep(1)
    raise ResetError(
        f"Timed out waiting for Rekognition collection '{collection_id}' to be deleted."
    )


def wait_for_collection_present(client, collection_id: str, timeout_seconds: int = 30) -> None:
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        try:
            if collection_exists(client, collection_id):
                return
        except ClientError as exc:
            raise ResetError(f"Could not confirm collection creation: {format_client_error(exc)}") from exc
        time.sleep(1)
    raise ResetError(
        f"Timed out waiting for Rekognition collection '{collection_id}' to become available."
    )


def reset_aws_collection(client, collection_id: str) -> None:
    print(f"[AWS] Resetting Rekognition collection '{collection_id}'...")

    try:
        if collection_exists(client, collection_id):
            client.delete_collection(CollectionId=collection_id)
            wait_for_collection_absent(client, collection_id)
            print(f"[AWS] Deleted collection '{collection_id}'.")
        else:
            print(f"[AWS] Collection '{collection_id}' was already absent.")

        client.create_collection(CollectionId=collection_id)
        wait_for_collection_present(client, collection_id)
        print(f"[AWS] Recreated empty collection '{collection_id}'.")

    except ClientError as exc:
        raise ResetError(f"AWS reset failed: {format_client_error(exc)}") from exc
    except Exception as exc:
        raise ResetError(f"AWS reset failed: {exc}") from exc


def backup_database() -> Path | None:
    if not DB_PATH.exists():
        print("[DB] attendance.db not found, so there is nothing to back up.")
        return None

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = time.strftime("%Y%m%d_%H%M%S")
    backup_path = BACKUP_DIR / f"attendance_backup_{timestamp}.db"
    shutil.copy2(DB_PATH, backup_path)
    print(f"[DB] Backup created: {backup_path}")
    return backup_path


def delete_local_database_files() -> list[Path]:
    removed: list[Path] = []
    for path in [DB_PATH, *SQLITE_SIDE_FILES]:
        if path.exists():
            try:
                path.unlink()
                removed.append(path)
            except PermissionError as exc:
                raise ResetError(
                    f"Could not delete '{path.name}'. It is probably still open. "
                    "Stop app.py and any camera client first, then run the reset again."
                ) from exc
    return removed


def recreate_empty_database() -> None:
    conn = sqlite3.connect(DB_PATH)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS persons (
                person_id  TEXT PRIMARY KEY,
                name       TEXT NOT NULL,
                role       TEXT DEFAULT '',
                face_id    TEXT,
                created_at TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS attendance (
                id                INTEGER PRIMARY KEY AUTOINCREMENT,
                person_id         TEXT,
                name              TEXT,
                timestamp         TEXT,
                date              TEXT,
                status            TEXT DEFAULT 'present',
                confidence        REAL,
                source_ip         TEXT,
                user_agent        TEXT,
                marked_via        TEXT DEFAULT 'legacy_api',
                latitude          REAL,
                longitude         REAL,
                location_status   TEXT DEFAULT '',
                location_accuracy REAL
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_attendance_person_date ON attendance(person_id, date)"
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_attendance_date ON attendance(date)")
        conn.commit()
    finally:
        conn.close()

    print(f"[DB] Recreated empty database at: {DB_PATH}")


def clean_pycache(project_dir: Path) -> int:
    removed_dirs = 0
    for path in project_dir.rglob("__pycache__"):
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
            removed_dirs += 1
    return removed_dirs


def reset_local_state(make_backup: bool, clear_pycache: bool) -> None:
    print("[DB] Resetting local SQLite state...")

    if make_backup:
        backup_database()

    removed_files = delete_local_database_files()
    if removed_files:
        print("[DB] Removed:")
        for path in removed_files:
            print(f"      - {path.name}")
    else:
        print("[DB] No existing SQLite files were present.")

    recreate_empty_database()

    if clear_pycache:
        removed_dirs = clean_pycache(PROJECT_DIR)
        print(f"[CACHE] Removed {removed_dirs} __pycache__ folder(s).")
    else:
        print("[CACHE] __pycache__ cleanup skipped.")


def main() -> int:
    args = parse_args()
    load_environment()
    reset_db, reset_aws = get_actions(args)

    print_plan(reset_db=reset_db, reset_aws=reset_aws)

    client = None
    region = None
    if reset_aws:
        client, region = get_aws_client()
        print(f"Using AWS region: {region}")
        preflight_aws(client, COLLECTION_ID)
        print()

    require_confirmation(args)
    print()

    # Safer order for a full reset:
    # 1) clear AWS collection first
    # 2) then clear local DB
    # If AWS reset fails, the local DB is left untouched.
    if reset_aws and client is not None:
        reset_aws_collection(client, COLLECTION_ID)
        print()

    if reset_db:
        reset_local_state(
            make_backup=not args.no_backup,
            clear_pycache=not args.skip_pycache_clean,
        )
        print()

    print("Reset complete.")
    print("Next steps:")
    print("  1) Start the backend again with: python app.py")
    print("  2) Open /admin and register people again")
    print("  3) Test one fresh attendance scan")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ResetError as exc:
        print(f"\nERROR: {exc}")
        raise SystemExit(1)
    except KeyboardInterrupt:
        print("\nReset cancelled by user.")
        raise SystemExit(1)
