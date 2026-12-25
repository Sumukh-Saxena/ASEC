"""Tests for automatic end-of-fest data and backup cleanup (DR-07)."""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

import pytest

from backend.__main__ import PRODUCTION_DB_PATH_KEY, main
from backend.backup import backup_database
from backend.cleanup import (
    CleanupNotDueError,
    _purge_database,
    run_festival_cleanup,
)
from backend.config import RetentionSettings
from backend.db.connection import connect
from backend.roster import seed_fake


def _seed_full_fest_db(tmp_path: Path) -> tuple[Path, Path, Path]:
    db_path = tmp_path / "fest.db"
    backup_dir = tmp_path / "backups"
    export_dir = tmp_path / "exports"
    export_dir.mkdir(parents=True, exist_ok=True)
    (export_dir / "asec-export-test").mkdir()
    (export_dir / "asec-export-test" / "tasks.json").write_text("{}", encoding="utf-8")

    seed_fake(db_path)

    conn = connect(db_path)
    try:
        conn.execute(
            "INSERT INTO source_group (id, vertical_id, discord_channel_id)"
            " VALUES (1, 1, 'chan-1')"
        )
        conn.execute(
            "INSERT INTO source_message"
            " (id, group_id, source, source_message_id, sender_person_id,"
            "  event_timestamp, received_at, content)"
            " VALUES (1, 1, 'discord', 'm-1', 1, '2026-10-01T10:00:00+00:00',"
            "  '2026-10-01T10:00:00+00:00', 'test festival message')"
        )
        conn.execute(
            "INSERT INTO bucket (id, group_id, start_event_timestamp,"
            " end_event_timestamp, processing_state)"
            " VALUES (1, 1, '2026-10-01T10:00:00+00:00', '2026-10-01T10:05:00+00:00', 'PROCESSED')"
        )
        conn.execute(
            "INSERT INTO bucket_message (bucket_id, message_id, group_id)"
            " VALUES (1, 1, 1)"
        )
        conn.execute(
            "INSERT INTO processing_attempt"
            " (id, bucket_id, stage, outcome, started_at, finished_at)"
            " VALUES (1, 1, 'RELEVANCE_CLASSIFICATION', 'SUCCEEDED',"
            "  '2026-10-01T10:05:00+00:00', '2026-10-01T10:05:01+00:00')"
        )
        conn.execute(
            "INSERT INTO proposal"
            " (id, attempt_id, bucket_id, primary_message_id, ptype, description,"
            "  assignment_mode, task_type, source_vertical_id, structurally_valid,"
            "  generated_at, model_id, model_version, prompt_version)"
            " VALUES (1, 1, 1, 1, 'TASK', 'test proposal', 'OPEN', 'INTERNAL', 1,"
            "  1, '2026-10-01T10:05:02+00:00', 'm', '1.0', 'p1')"
        )
        conn.execute(
            "INSERT INTO consent_record"
            " (person_id, festival_id, notice_version, accepted_at, text_sha256)"
            " VALUES (1, 'fest-2026', 'v1', '2026-10-01T09:00:00+00:00', ?)",
            ("a" * 64,),
        )
        conn.commit()
    finally:
        conn.close()

    (tmp_path / "fest.db.worker.heartbeat").write_text("{}", encoding="utf-8")
    backup_database(db_path, backup_dir)
    return db_path, backup_dir, export_dir


def test_cleanup_refuses_before_retention_date(tmp_path: Path) -> None:
    db_path, backup_dir, export_dir = _seed_full_fest_db(tmp_path)
    retention = RetentionSettings(
        festival_end_date=date(2026, 10, 15),
        retention_months=3,
    )

    with pytest.raises(CleanupNotDueError):
        run_festival_cleanup(
            db_path,
            retention=retention,
            today=date(2026, 10, 14),
            backup_dir=backup_dir,
            export_dir=export_dir,
            confirm_off_host_purged=True,
        )
    with pytest.raises(CleanupNotDueError):
        run_festival_cleanup(
            db_path,
            retention=retention,
            today=date(2027, 1, 14),
            backup_dir=backup_dir,
            export_dir=export_dir,
            confirm_off_host_purged=True,
        )

    # Unset festival_end_date also refuses
    with pytest.raises(CleanupNotDueError):
        run_festival_cleanup(
            db_path,
            retention=RetentionSettings(festival_end_date=None, retention_months=3),
            today=date(2027, 1, 20),
            backup_dir=backup_dir,
            confirm_off_host_purged=True,
        )

    connection = connect(db_path)
    try:
        assert connection.execute("SELECT COUNT(*) FROM source_message").fetchone()[0] == 1
    finally:
        connection.close()
    assert list(backup_dir.glob("asec-backup-*.sqlite3"))
    assert (export_dir / "asec-export-test" / "tasks.json").is_file()
    assert (tmp_path / "fest.db.worker.heartbeat").is_file()


def test_database_purge_removes_notification_and_leave_children_in_fk_order(
    tmp_path: Path,
) -> None:
    db_path, _backup_dir, _export_dir = _seed_full_fest_db(tmp_path)
    conn = connect(db_path)
    try:
        conn.execute(
            "INSERT INTO vertical_leave_request"
            " (id, person_id, vertical_id, manager_id, status, requested_at)"
            " VALUES (1, 1, 1, 1, 'PENDING', '2026-10-01T10:00:00+00:00')"
        )
        conn.execute(
            "INSERT INTO notification"
            " (id, event_type, recipient_person_id, dedupe_key, leave_request_id,"
            "  delivery_state, created_at)"
            " VALUES (1, 'LEAVE_REQUEST_CREATED', 1, 'leave:1', 1, 'PENDING',"
            "  '2026-10-01T10:00:00+00:00')"
        )
        conn.execute(
            "INSERT INTO notification_attempt"
            " (notification_id, attempt_number, outcome, recorded_at)"
            " VALUES (1, 1, 'SUCCEEDED', '2026-10-01T10:00:01+00:00')"
        )
        conn.execute(
            "INSERT INTO notification_read (notification_id, read_at)"
            " VALUES (1, '2026-10-01T10:00:02+00:00')"
        )
        conn.commit()

        deleted_rows, clean = _purge_database(conn)

        assert deleted_rows >= 4
        assert clean is True
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        conn.close()


def test_database_purge_deletes_roster_admin_audit_and_restores_trigger(
    tmp_path: Path,
) -> None:
    from backend.roster import add_or_replace_leader, correct_person_identity

    db_path, _backup_dir, _export_dir = _seed_full_fest_db(tmp_path)
    conn = connect(db_path)
    try:
        # Correct a leader's phone (writes roster_admin_audit row).
        head_roll = str(
            conn.execute(
                "SELECT roll_number FROM person WHERE role = 'Head' ORDER BY id LIMIT 1"
            ).fetchone()[0]
        )
        head_vertical = int(
            conn.execute(
                "SELECT pv.vertical_id FROM person_vertical AS pv"
                " JOIN person AS p ON p.id = pv.person_id"
                " WHERE p.roll_number = ? LIMIT 1",
                (head_roll,),
            ).fetchone()[0]
        )
        correct_person_identity(
            conn,
            roll_number=head_roll,
            field="phone",
            new_value="+919999900001",
            reason="fix phone typo",
            now="2026-10-02T10:00:00+00:00",
            commit=True,
        )
        # Replace that leader (writes another roster_admin_audit row).
        add_or_replace_leader(
            conn,
            role="Head",
            name="Replacement Head",
            roll_number="REPLACE-HEAD-01",
            phone="+919999900002",
            vertical_ids=(head_vertical,),
            reports_to_roll_number=None,
            replace_roll_number=head_roll,
            reason="leader handover",
            now="2026-10-03T10:00:00+00:00",
            commit=True,
        )
        assert (
            conn.execute("SELECT COUNT(*) FROM roster_admin_audit").fetchone()[0]
            == 2
        )

        # Direct DELETE outside cleanup must still be blocked by the trigger.
        with pytest.raises(sqlite3.IntegrityError, match="append_only"):
            conn.execute("DELETE FROM roster_admin_audit")

        deleted_rows, clean = _purge_database(conn)

        assert deleted_rows >= 2
        assert clean is True
        assert (
            conn.execute("SELECT COUNT(*) FROM roster_admin_audit").fetchone()[0]
            == 0
        )
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        # Trigger must still exist and block deletes after cleanup.
        trigger_row = conn.execute(
            "SELECT name FROM sqlite_master"
            " WHERE type = 'trigger' AND name = 'roster_admin_audit_no_delete'"
        ).fetchone()
        assert trigger_row is not None
    finally:
        conn.close()


def test_cleanup_stays_incomplete_without_off_host_cleanup_and_preserves_data(
    tmp_path: Path,
) -> None:
    db_path, backup_dir, export_dir = _seed_full_fest_db(tmp_path)
    retention = RetentionSettings(
        festival_end_date=date(2026, 10, 15),
        retention_months=3,
    )

    result = run_festival_cleanup(
        db_path,
        retention=retention,
        today=date(2027, 1, 15),
        backup_dir=backup_dir,
        export_dir=export_dir,
        confirm_off_host_purged=True,
    )
    assert result.completed is False
    assert result.deleted_rows == 0
    assert result.deleted_backups == 0
    assert result.deleted_exports == 0
    assert result.deleted_temp_files == 0
    assert "off_host_cleanup_unimplemented" in result.unresolved_locations
    assert list(backup_dir.glob("asec-backup-*.sqlite3"))
    assert (export_dir / "asec-export-test" / "tasks.json").is_file()
    assert (tmp_path / "fest.db.worker.heartbeat").is_file()

    # Incomplete cleanup must not modify the database or preserved configuration.
    conn = sqlite3.connect(db_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM source_message").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM consent_record").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] > 0
        assert conn.execute("SELECT COUNT(*) FROM vertical").fetchone()[0] > 0
        assert conn.execute("SELECT COUNT(*) FROM source_group").fetchone()[0] == 1
    finally:
        conn.close()

    # Repeating the incomplete attempt remains non-destructive.
    second = run_festival_cleanup(
        db_path,
        retention=retention,
        today=date(2027, 1, 16),
        backup_dir=backup_dir,
        export_dir=export_dir,
        confirm_off_host_purged=True,
    )
    assert second.completed is False
    assert second.deleted_rows == 0
    assert second.deleted_backups == 0


def test_cleanup_requires_backup_and_export_locations_before_any_purge(
    tmp_path: Path,
) -> None:
    db_path, backup_dir, _export_dir = _seed_full_fest_db(tmp_path)
    retention = RetentionSettings(
        festival_end_date=date(2026, 10, 15),
        retention_months=3,
    )

    partial = run_festival_cleanup(
        db_path,
        retention=retention,
        today=date(2027, 1, 15),
    )
    assert partial.completed is False
    assert "local_backups_unchecked" in partial.unresolved_locations
    assert "exports_unchecked" in partial.unresolved_locations
    assert "off_host_cleanup_unimplemented" in partial.unresolved_locations
    assert partial.deleted_rows == 0

    missing_exports = run_festival_cleanup(
        db_path,
        retention=retention,
        today=date(2027, 1, 15),
        backup_dir=backup_dir,
        confirm_off_host_purged=True,
    )
    assert missing_exports.completed is False
    assert "exports_unchecked" in missing_exports.unresolved_locations
    assert missing_exports.deleted_rows == 0
    assert missing_exports.deleted_backups == 0

    connection = connect(db_path)
    try:
        assert connection.execute("SELECT COUNT(*) FROM source_message").fetchone()[0] == 1
    finally:
        connection.close()
    assert list(backup_dir.glob("asec-backup-*.sqlite3"))


def test_cleanup_does_not_claim_completion_or_purge_with_unresolved_symlinks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path, backup_dir, export_dir = _seed_full_fest_db(tmp_path)
    suspect = backup_dir / "asec-backup-symlink.sqlite3"
    suspect.write_text("synthetic backup reference", encoding="utf-8")
    real_is_symlink = Path.is_symlink
    monkeypatch.setattr(
        Path,
        "is_symlink",
        lambda path: path == suspect or real_is_symlink(path),
    )

    result = run_festival_cleanup(
        db_path,
        retention=RetentionSettings(
            festival_end_date=date(2026, 10, 15),
            retention_months=3,
        ),
        today=date(2027, 1, 15),
        backup_dir=backup_dir,
        export_dir=export_dir,
        confirm_off_host_purged=True,
    )

    assert result.completed is False
    assert "local_backup_symlinks_unresolved" in result.unresolved_locations
    assert suspect.is_file()
    assert (export_dir / "asec-export-test" / "tasks.json").is_file()
    connection = connect(db_path)
    try:
        assert connection.execute("SELECT COUNT(*) FROM source_message").fetchone()[0] == 1
    finally:
        connection.close()


def test_cli_cleanup_exits_nonzero_until_all_locations_resolved(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db_path, backup_dir, _export_dir = _seed_full_fest_db(tmp_path)
    cfg = {
        PRODUCTION_DB_PATH_KEY: str(db_path),
        "FESTIVAL_END_DATE": "2026-10-15",
        "RETENTION_MONTHS": "3",
    }
    from backend.config import Config

    # Missing required locations and unsupported off-host cleanup are incomplete.
    code_incomplete = main(
        ["cleanup", "--backup-dir", str(backup_dir)],
        config=Config(cfg),
        now=lambda: "2027-01-15T00:00:00+00:00",
    )
    assert code_incomplete == 3
    out_incomplete = capsys.readouterr().out
    assert "completed=False" in out_incomplete
    assert "exports_unchecked" in out_incomplete
    assert "off_host_cleanup_unimplemented" in out_incomplete

    # Confirmation cannot claim off-host deletion that this code does not do.
    code_still_incomplete = main(
        ["cleanup", "--backup-dir", str(backup_dir), "--confirm-off-host-purged"],
        config=Config(cfg),
        now=lambda: "2027-01-15T00:00:00+00:00",
    )
    assert code_still_incomplete == 3
    out_still_incomplete = capsys.readouterr().out
    assert "completed=False" in out_still_incomplete
    assert "off_host_cleanup_unimplemented" in out_still_incomplete

    connection = connect(db_path)
    try:
        assert connection.execute("SELECT COUNT(*) FROM source_message").fetchone()[0] == 1
    finally:
        connection.close()
    assert list(backup_dir.glob("asec-backup-*.sqlite3"))
    assert (_export_dir / "asec-export-test" / "tasks.json").is_file()
