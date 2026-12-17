"""Tests for automatic end-of-fest data and backup cleanup (DR-07)."""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

import pytest

from backend.__main__ import PRODUCTION_DB_PATH_KEY, main
from backend.backup import backup_database
from backend.cleanup import (
    FESTIVAL_TABLES,
    CleanupNotDueError,
    run_festival_cleanup,
)
from backend.config import RetentionSettings
from backend.db.connection import connect
from backend.delivery_lock import CleanupAlreadyRunning, cleanup_lock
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
            "INSERT INTO bucket (id, group_id, start_event_timestamp, end_event_timestamp, processing_state)"
            " VALUES (1, 1, '2026-10-01T10:00:00+00:00', '2026-10-01T10:05:00+00:00', 'PROCESSED')"
        )
        conn.execute("INSERT INTO bucket_message (bucket_id, message_id, group_id) VALUES (1, 1, 1)")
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


def test_cleanup_purges_all_festival_data_and_backups_and_preserves_config(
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
    assert result.completed is True
    assert result.deleted_rows > 0
    assert result.deleted_backups == 1
    assert result.deleted_exports == 1
    assert result.deleted_temp_files == 1
    assert result.unresolved_locations == ()
    assert list(backup_dir.glob("asec-backup-*.sqlite3")) == []
    assert list(export_dir.iterdir()) == []

    # Verify all festival tables are empty while schema_migrations, vertical, source_group remain
    conn = sqlite3.connect(db_path)
    try:
        for table in FESTIVAL_TABLES:
            assert conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] > 0
        assert conn.execute("SELECT COUNT(*) FROM vertical").fetchone()[0] > 0
        assert conn.execute("SELECT COUNT(*) FROM source_group").fetchone()[0] == 1
    finally:
        conn.close()

    # Idempotent second run succeeds cleanly
    second = run_festival_cleanup(
        db_path,
        retention=retention,
        today=date(2027, 1, 16),
        backup_dir=backup_dir,
        export_dir=export_dir,
        confirm_off_host_purged=True,
    )
    assert second.completed is True
    assert second.deleted_rows == 0
    assert second.deleted_backups == 0


def test_cleanup_resumes_after_interrupted_run_and_blocks_concurrent_runs(
    tmp_path: Path,
) -> None:
    db_path, backup_dir, _export_dir = _seed_full_fest_db(tmp_path)
    retention = RetentionSettings(
        festival_end_date=date(2026, 10, 15),
        retention_months=3,
    )

    with cleanup_lock(db_path):
        with pytest.raises(CleanupAlreadyRunning):
            run_festival_cleanup(
                db_path,
                retention=retention,
                today=date(2027, 1, 15),
                backup_dir=backup_dir,
                confirm_off_host_purged=True,
            )

    # Simulate an interrupted run: first call omits backup_dir and off-host confirmation
    partial = run_festival_cleanup(
        db_path,
        retention=retention,
        today=date(2027, 1, 15),
    )
    assert partial.completed is False
    assert "local_backups_unchecked" in partial.unresolved_locations
    assert "off_host_backups_unverified" in partial.unresolved_locations

    # Resuming with backup_dir and off-host confirmation completes cleanly
    resumed = run_festival_cleanup(
        db_path,
        retention=retention,
        today=date(2027, 1, 15),
        backup_dir=backup_dir,
        confirm_off_host_purged=True,
    )
    assert resumed.completed is True
    assert resumed.deleted_backups == 1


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

    # Incomplete without --confirm-off-host-purged -> exit 3
    code_incomplete = main(
        ["cleanup", "--backup-dir", str(backup_dir)],
        config=Config(cfg),
        now=lambda: "2027-01-15T00:00:00+00:00",
    )
    assert code_incomplete == 3
    out_incomplete = capsys.readouterr().out
    assert "completed=False" in out_incomplete
    assert "off_host_backups_unverified" in out_incomplete

    # Complete with --confirm-off-host-purged -> exit 0
    code_complete = main(
        ["cleanup", "--backup-dir", str(backup_dir), "--confirm-off-host-purged"],
        config=Config(cfg),
        now=lambda: "2027-01-15T00:00:00+00:00",
    )
    assert code_complete == 0
    out_complete = capsys.readouterr().out
    assert "completed=True" in out_complete
    assert "unresolved=none" in out_complete
