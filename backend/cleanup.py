"""Fail-closed end-of-fest data cleanup (DR-07).

Cleanup is gated on the configured retention date
(``FESTIVAL_END_DATE`` + ``RETENTION_MONTHS``) and remains disabled until local
storage and off-host cleanup can all be validated. The current implementation
reports unresolved prerequisites without deleting database or local data.
"""

from __future__ import annotations

import logging
import re
import sqlite3
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from backend.backup import _directory_lock, _load_manifest, _write_manifest
from backend.config import RetentionSettings, retention_due
from backend.db.connection import connect, transaction
from backend.delivery_lock import cleanup_lock

logger = logging.getLogger("asec.cleanup")

_BACKUP_FILE_RE = re.compile(r"^asec-backup-\d{8}T\d{12}Z-[0-9a-f]{8}\.sqlite3$")
_BACKUP_TMP_RE = re.compile(r"^\..+\.tmp$")
OFF_HOST_CLEANUP_IMPLEMENTED = False

#: Ordered leaf-to-root so ``PRAGMA foreign_keys = ON`` holds throughout.
FESTIVAL_TABLES: tuple[str, ...] = (
    "notification_read",
    "notification_attempt",
    "notification",
    "vertical_leave_request",
    "task_escalation_action",
    "task_escalation",
    "fco_ah_contact_lookup",
    "task_delegation_history",
    "task_delegation",
    "announcement_audience_vertical",
    "announcement",
    "approval_decision",
    "approval_recipient",
    "approval_request",
    "task_affected_vertical",
    "task_attribute",
    "task_history",
    "task_assignee",
    "task",
    "revision_assignee",
    "revision_affected_vertical",
    "revision_attribute",
    "proposal_revision",
    "proposal_decision",
    "proposal_assignee",
    "proposal_affected_vertical",
    "proposal_attribute",
    "proposal_context_message",
    "proposal",
    "proposal_attempt_input",
    "relevance_attempt_input",
    "latency_measurement",
    "relevance_correction",
    "relevance_decision",
    "processing_attempt",
    "evaluation_case_result",
    "evaluation_run",
    "bucket_message",
    "bucket",
    "message_mention",
    "message_reaction",
    "source_message",
    "source_group_progress",
    "source_group_clock",
    "replay_batch",
    "discord_interaction",
    "idempotency_key",
    "auth_source_attempt",
    "auth_attempt",
    "auth_session",
    "discord_oauth_state",
    "otp_challenge",
    "push_endpoint",
    "authorization_denial",
    "consent_record",
    "person_correction",
    "roster_override_audit",
    "roster_admin_audit",
    "person_vertical",
    "person",
)


class CleanupError(Exception):
    """Base error for end-of-fest cleanup failures."""


class CleanupNotDueError(CleanupError):
    """Raised when cleanup is attempted before the configured retention date."""


@dataclass(frozen=True)
class CleanupResult:
    """Summary of one end-of-fest cleanup execution (counts/status only)."""

    completed: bool
    deleted_rows: int
    deleted_backups: int
    deleted_exports: int
    deleted_temp_files: int
    unresolved_locations: tuple[str, ...]


def _existing_tables(connection: sqlite3.Connection) -> set[str]:
    return {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }


def _purge_database(connection: sqlite3.Connection) -> tuple[int, bool]:
    existing = _existing_tables(connection)
    targets = [table for table in FESTIVAL_TABLES if table in existing]
    deleted_rows = 0
    with transaction(connection):
        if "person_vertical" in targets:
            connection.execute("UPDATE person_vertical SET reports_to = NULL")
        # Temporarily drop the append-only DELETE trigger on roster_admin_audit
        # only inside this atomic purge transaction, then restore it immediately.
        saved_trigger_sql: str | None = None
        if "roster_admin_audit" in targets:
            row = connection.execute(
                "SELECT sql FROM sqlite_master"
                " WHERE type = 'trigger' AND name = 'roster_admin_audit_no_delete'"
            ).fetchone()
            if row is not None and row[0]:
                saved_trigger_sql = str(row[0])
                connection.execute("DROP TRIGGER roster_admin_audit_no_delete")
        try:
            for table in targets:
                cursor = connection.execute(f'DELETE FROM "{table}"')
                deleted_rows += max(0, int(cursor.rowcount))
        finally:
            if saved_trigger_sql is not None:
                connection.execute(saved_trigger_sql)
    connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    connection.execute("VACUUM")
    remaining = 0
    for table in targets:
        row = connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()
        if row is not None:
            remaining += int(row[0])
    return deleted_rows, remaining == 0


def _purge_backups(backup_dir: Path) -> tuple[int, bool]:
    if not backup_dir.exists():
        return 0, True
    deleted = 0
    with _directory_lock(backup_dir):
        try:
            _load_manifest(backup_dir)
        except Exception:  # noqa: BLE001 - still purge all backup files on cleanup
            pass
        for entry in list(backup_dir.iterdir()):
            if entry.is_symlink():
                continue
            if _BACKUP_FILE_RE.fullmatch(entry.name) or _BACKUP_TMP_RE.fullmatch(
                entry.name
            ):
                entry.unlink()
                deleted += 1
        _write_manifest(backup_dir, [])
        remaining = [
            entry.name
            for entry in backup_dir.iterdir()
            if _BACKUP_FILE_RE.fullmatch(entry.name)
        ]
    return deleted, len(remaining) == 0


def _purge_exports(export_dir: Path) -> tuple[int, bool]:
    if not export_dir.exists():
        return 0, True
    deleted = 0
    for entry in list(export_dir.iterdir()):
        if entry.is_symlink():
            continue
        if entry.is_file():
            entry.unlink()
            deleted += 1
        elif entry.is_dir():
            for child in sorted(entry.rglob("*"), reverse=True):
                if child.is_file() or child.is_symlink():
                    child.unlink()
                elif child.is_dir():
                    child.rmdir()
            entry.rmdir()
            deleted += 1
    remaining = [p for p in export_dir.iterdir() if not p.is_symlink()]
    return deleted, len(remaining) == 0


def _purge_temp_files(database: Path) -> int:
    deleted = 0
    parent = database.parent
    if not parent.is_dir():
        return 0
    db_name = database.name
    for candidate in (
        parent / f"{db_name}.worker.heartbeat",
        parent / f"{db_name}.deliver.heartbeat",
    ):
        if candidate.is_file():
            candidate.unlink()
            deleted += 1
    for entry in list(parent.iterdir()):
        if (
            entry.is_file()
            and entry.name.startswith(f".{db_name}.")
            and entry.name.endswith(".tmp")
        ):
            entry.unlink()
            deleted += 1
    return deleted


def _storage_symlink_status(directory: Path) -> str | None:
    """Return a problem marker if a required storage directory is unsafe."""
    location = directory.absolute()
    if any(path.is_symlink() for path in (location, *location.parents)):
        return "symlink"
    if not location.is_dir():
        return "unavailable"
    if any(path.is_symlink() for path in location.rglob("*")):
        return "symlink"
    return None


def run_festival_cleanup(
    database: str | Path,
    *,
    retention: RetentionSettings,
    today: date,
    backup_dir: str | Path | None = None,
    export_dir: str | Path | None = None,
    confirm_off_host_purged: bool = False,
    busy_timeout_ms: int | None = None,
) -> CleanupResult:
    """Return incomplete without deleting while cleanup prerequisites are unresolved."""
    if not retention_due(today, retention.festival_end_date, retention.retention_months):
        raise CleanupNotDueError(
            "festival cleanup is not due before the configured retention date"
        )
    db_path = Path(database).resolve()
    if not db_path.is_file():
        raise CleanupError("database file does not exist")

    unresolved: list[str] = []
    if backup_dir is None:
        unresolved.append("local_backups_unchecked")
    else:
        backup_status = _storage_symlink_status(Path(backup_dir))
        if backup_status == "symlink":
            unresolved.append("local_backup_symlinks_unresolved")
        elif backup_status == "unavailable":
            unresolved.append("local_backups_unresolved")

    if export_dir is None:
        unresolved.append("exports_unchecked")
    else:
        export_status = _storage_symlink_status(Path(export_dir))
        if export_status == "symlink":
            unresolved.append("export_symlinks_unresolved")
        elif export_status == "unavailable":
            unresolved.append("exports_unresolved")

    # A caller's confirmation flag cannot replace cleanup/verification support.
    if not OFF_HOST_CLEANUP_IMPLEMENTED:
        unresolved.append("off_host_cleanup_unimplemented")
    if unresolved:
        locations = tuple(unresolved)
        logger.info(
            "cleanup completed=False deleted_rows=0 deleted_backups=0 "
            "deleted_exports=0 deleted_temp_files=0 unresolved=%s",
            ",".join(locations),
        )
        return CleanupResult(
            completed=False,
            deleted_rows=0,
            deleted_backups=0,
            deleted_exports=0,
            deleted_temp_files=0,
            unresolved_locations=locations,
        )

    deleted_rows = 0
    deleted_backups = 0
    deleted_exports = 0
    deleted_temp_files = 0

    with cleanup_lock(db_path):
        connection = connect(db_path, busy_timeout_ms=busy_timeout_ms)
        try:
            deleted_rows, db_clean = _purge_database(connection)
            if not db_clean:
                unresolved.append("database_festival_rows_remain")
        finally:
            connection.close()

        deleted_temp_files = _purge_temp_files(db_path)

        if backup_dir is None:
            unresolved.append("local_backups_unchecked")
        else:
            deleted_backups, backups_clean = _purge_backups(Path(backup_dir).resolve())
            if not backups_clean:
                unresolved.append("local_backups_remain")

        if export_dir is not None:
            deleted_exports, exports_clean = _purge_exports(Path(export_dir).resolve())
            if not exports_clean:
                unresolved.append("export_files_remain")

        if not confirm_off_host_purged:
            unresolved.append("off_host_backups_unverified")

    completed = len(unresolved) == 0
    logger.info(
        "cleanup completed=%s deleted_rows=%s deleted_backups=%s deleted_exports=%s unresolved=%s",
        completed,
        deleted_rows,
        deleted_backups,
        deleted_exports,
        ",".join(unresolved) if unresolved else "none",
    )
    return CleanupResult(
        completed=completed,
        deleted_rows=deleted_rows,
        deleted_backups=deleted_backups,
        deleted_exports=deleted_exports,
        deleted_temp_files=deleted_temp_files,
        unresolved_locations=tuple(unresolved),
    )
