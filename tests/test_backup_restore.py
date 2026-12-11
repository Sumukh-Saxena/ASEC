from __future__ import annotations

import json
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from backend import backup as backup_module
from backend.__main__ import PRODUCTION_DB_PATH_KEY, main
from backend.backup import BackupError, backup_database, restore_database
from backend.config import Config
from backend.db.connection import connect
from backend.db.migrations import MigrationError
from tests.api_fixtures import seed_database


def _db(path: Path) -> None:
    conn = connect(path)
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS sample (id INTEGER PRIMARY KEY, value TEXT)")
        conn.execute("INSERT INTO sample(value) VALUES ('before')")
    finally:
        conn.close()


def test_backup_is_verified_snapshot_including_concurrent_wal_writes(tmp_path: Path) -> None:
    source = tmp_path / "live.db"
    _db(source)
    conn = connect(source)
    conn.execute("INSERT INTO sample(value) VALUES ('wal-committed')")
    start = threading.Event()
    done = threading.Event()

    def writer() -> None:
        start.wait()
        writer_conn = connect(source)
        for index in range(150):
            writer_conn.execute("INSERT INTO sample(value) VALUES (?)", (f"writer-{index}",))
        writer_conn.close()
        done.set()

    thread = threading.Thread(target=writer)
    thread.start()
    start.set()
    result = backup_database(source, tmp_path / "backups")
    done.wait(timeout=10)
    thread.join(timeout=10)
    conn.close()

    copied = sqlite3.connect(result.path)
    try:
        assert copied.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        values = [row[0] for row in copied.execute("SELECT value FROM sample")]
        assert "before" in values
        assert "wal-committed" in values
        assert 2 <= len(values) <= 152
    finally:
        copied.close()


def test_concurrent_backup_publications_keep_manifest_consistent(tmp_path: Path) -> None:
    source = tmp_path / "source.db"
    _db(source)
    destination = tmp_path / "backups"
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(lambda _: backup_database(source, destination), range(2))
        )
    names = {result.path.name for result in results if result.path is not None}
    assert len(names) == 2
    manifest = json.loads((destination / "manifest.json").read_text(encoding="utf-8"))
    assert set(manifest["backups"]) == names
    assert len(list(destination.glob("asec-backup-*.sqlite3"))) == 2


def test_backup_refuses_repository_destination_and_dry_run_does_not_write(tmp_path: Path) -> None:
    source = tmp_path / "source.db"
    _db(source)
    with pytest.raises(BackupError):
        backup_database(source, Path(__file__).resolve().parents[1] / "s10-backups")
    result = backup_database(source, tmp_path / "backups", keep=1, dry_run=True)
    assert result.path is None
    assert not (tmp_path / "backups").exists()
    empty_destination = tmp_path / "empty-backups"
    empty_destination.mkdir()
    assert backup_database(source, empty_destination, keep=2, dry_run=True).would_prune == ()
    assert list(empty_destination.iterdir()) == []


def test_backup_does_not_modify_live_database_file(tmp_path: Path) -> None:
    source = tmp_path / "source.db"
    _db(source)
    original = source.read_bytes()
    backup_database(source, tmp_path / "backups")
    assert source.read_bytes() == original


def test_pruning_never_removes_unowned_files(tmp_path: Path) -> None:
    source = tmp_path / "source.db"
    _db(source)
    destination = tmp_path / "backups"
    destination.mkdir()
    unowned = destination / "asec-backup-20000101T000000000000Z-deadbeef.sqlite3"
    unowned.write_bytes(b"user file")
    try:
        backup_database(source, destination, keep=1)
    except BackupError:
        pass
    assert unowned.read_bytes() == b"user file"


def test_retention_prunes_only_old_owned_backups_and_dry_run_only_previews(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source.db"
    _db(source)
    destination = tmp_path / "backups"
    first = backup_database(source, destination).path
    second = backup_database(source, destination).path
    third = backup_database(source, destination).path
    assert first is not None and second is not None and third is not None

    preview = backup_database(source, destination, keep=1, dry_run=True)
    assert set(preview.would_prune) == {first, second}
    assert first.exists() and second.exists() and third.exists()

    result = backup_database(source, destination, keep=2)
    assert result.path is not None
    assert set(result.pruned) == {first, second}
    assert not first.exists() and not second.exists()
    assert third.exists() and result.path.exists()


def test_corrupt_manifest_disables_pruning(tmp_path: Path) -> None:
    source = tmp_path / "source.db"
    _db(source)
    destination = tmp_path / "backups"
    first = backup_database(source, destination)
    (destination / "manifest.json").write_text("{bad", encoding="utf-8")
    with pytest.raises(BackupError):
        backup_database(source, destination, keep=1)
    assert first.path is not None and first.path.exists()


def test_backup_must_run_verification_before_manifest_publication(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "source.db"
    _db(source)
    original = backup_module._verify
    calls = 0

    def counted(path: Path, expected: dict[str, int] | None = None) -> dict[str, int]:
        nonlocal calls
        calls += 1
        return original(path, expected)

    monkeypatch.setattr(backup_module, "_verify", counted)
    result = backup_database(source, tmp_path / "backups")
    assert result.path is not None and calls == 1
    assert (tmp_path / "backups" / "manifest.json").exists()


def test_failed_verification_never_records_or_publishes_backup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "source.db"
    _db(source)
    destination = tmp_path / "backups"

    def reject_copy(path: Path, expected: dict[str, int] | None = None) -> dict[str, int]:
        raise BackupError("synthetic integrity failure")

    monkeypatch.setattr(backup_module, "_verify", reject_copy)
    with pytest.raises(BackupError):
        backup_database(source, destination)
    assert not list(destination.glob("asec-backup-*.sqlite3"))
    assert not (destination / "manifest.json").exists()


def test_manifest_interruption_is_detected_and_never_allows_pruning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "source.db"
    _db(source)
    destination = tmp_path / "backups"

    def interrupt_manifest(directory: Path, names: list[str]) -> None:
        raise OSError("synthetic interruption")

    monkeypatch.setattr(backup_module, "_write_manifest", interrupt_manifest)
    with pytest.raises(BackupError):
        backup_database(source, destination)
    published = list(destination.glob("asec-backup-*.sqlite3"))
    assert len(published) == 1
    monkeypatch.undo()
    with pytest.raises(BackupError, match="manifest"):
        backup_database(source, destination, keep=1)
    assert published[0].exists()


def test_restore_refuses_existing_target_and_preserves_it(tmp_path: Path) -> None:
    source = tmp_path / "source.db"
    _db(source)
    backup = backup_database(source, tmp_path / "backups")
    assert backup.path is not None
    target = tmp_path / "target.db"
    target.write_bytes(b"keep me")
    with pytest.raises(BackupError):
        restore_database(backup.path, target)
    assert target.read_bytes() == b"keep me"


def test_restore_does_not_overwrite_target_created_during_verification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "source.db"
    _db(source)
    backup = backup_database(source, tmp_path / "backups")
    assert backup.path is not None
    target = tmp_path / "restored.db"
    original = backup_module._verify
    count = 0

    def create_target_after_source_check(
        path: Path, expected: dict[str, int] | None = None
    ) -> dict[str, int]:
        nonlocal count
        count += 1
        result = original(path, expected)
        if count == 2:
            target.write_bytes(b"concurrent target")
        return result

    monkeypatch.setattr(backup_module, "_verify", create_target_after_source_check)
    with pytest.raises(BackupError):
        restore_database(backup.path, target)
    assert target.read_bytes() == b"concurrent target"


def test_restore_publishes_verified_database_without_overwriting(tmp_path: Path) -> None:
    source = tmp_path / "source.db"
    _db(source)
    backup = backup_database(source, tmp_path / "backups")
    assert backup.path is not None
    target = tmp_path / "restored.db"
    restore_database(backup.path, target)
    conn = sqlite3.connect(target)
    try:
        assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert conn.execute("SELECT count(*) FROM sample").fetchone() == (1,)
    finally:
        conn.close()


def test_migrate_dry_run_is_read_only_and_does_not_create_backup(tmp_path: Path, capsys) -> None:
    database = tmp_path / "unmigrated.db"
    connection = sqlite3.connect(database)
    connection.execute("CREATE TABLE sample(value TEXT)")
    connection.commit()
    connection.close()
    before = database.read_bytes()
    backup_dir = tmp_path / "backups"

    code = main(["migrate", "--db", str(database), "--backup-dir", str(backup_dir), "--dry-run"])

    assert code == 0
    assert "pending migrations" in capsys.readouterr().out
    assert database.read_bytes() == before
    assert not backup_dir.exists()


def test_migration_does_not_start_when_backup_fails(tmp_path: Path, capsys) -> None:
    database = tmp_path / "unmigrated.db"
    connection = sqlite3.connect(database)
    connection.execute("CREATE TABLE sample(value TEXT)")
    connection.commit()
    connection.close()
    before = database.read_bytes()
    # The repository is never a valid backup destination.
    repository_backup_dir = Path(__file__).resolve().parents[1] / "invalid-backups"
    code = main(
        ["migrate", "--db", str(database), "--backup-dir", str(repository_backup_dir)]
    )
    assert code == 1
    assert "migration failed" in capsys.readouterr().err
    assert database.read_bytes() == before


def test_backup_cli_uses_configured_database(tmp_path: Path, capsys) -> None:
    database = tmp_path / "source.db"
    _db(database)
    destination = tmp_path / "backups"
    code = main(
        ["backup", "--dest", str(destination)],
        config=Config({PRODUCTION_DB_PATH_KEY: str(database)}),
    )
    assert code == 0
    assert "verified backup:" in capsys.readouterr().out
    assert list(destination.glob("asec-backup-*.sqlite3"))


def test_real_migrate_publishes_verified_backup_before_applying(tmp_path: Path, capsys) -> None:
    database = tmp_path / "migrated.db"
    seed_database(database)
    destination = tmp_path / "backups"
    code = main(["migrate", "--db", str(database), "--backup-dir", str(destination)])
    assert code == 0
    output = capsys.readouterr().out
    assert "verified pre-migration backup:" in output
    assert list(destination.glob("asec-backup-*.sqlite3"))


def test_failed_migration_keeps_backup_and_does_not_restore(
    tmp_path: Path, capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "migrated.db"
    seed_database(database)
    before = database.read_bytes()
    destination = tmp_path / "backups"

    def fail_migration(connection: sqlite3.Connection) -> list[int]:
        raise MigrationError("synthetic migration failure")

    monkeypatch.setattr("backend.__main__.apply_migrations", fail_migration)
    code = main(["migrate", "--db", str(database), "--backup-dir", str(destination)])
    error = capsys.readouterr().err
    assert code == 1
    assert "verified backup retained at" in error
    assert list(destination.glob("asec-backup-*.sqlite3"))
    assert database.read_bytes() == before
