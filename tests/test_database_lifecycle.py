"""Database lifecycle tests (Slice B): identity, adoption, import, reset, CLI."""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from backend.__main__ import main
from backend.backup import backup_database
from backend.db.connection import connect
from backend.db.identity import (
    check_profile_database,
    read_identity,
)
from backend.db.migrations import (
    MigrationError,
    apply_migrations,
    schema_is_current,
)
from backend.delivery_lock import api_service_lock, delivery_lock, service_lock
from backend.deployment import load_deployment_profile
from backend.lifecycle import (
    LifecycleError,
    create_testing_database,
    database_status,
    import_database,
    init_database,
    reset_testing_database,
    verify_profile_database,
)
from backend.roster import apply_full_fest_roster
from tests.deployment_fixtures import (
    SYNTHETIC_HMAC_KEY,
    write_profile,
)
from tests.notification_fixtures import (
    add_notification,
    add_proposal,
    add_task,
    seed_message_chain,
)

IMPORT_NOW = "2026-12-26T12:00:00+00:00"
T0 = "2026-11-01T10:00:00+00:00"
TOKEN = "synthetic-import-token-never-real"


@pytest.fixture(autouse=True)
def _no_ambient_managed_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    from backend.deployment import PROFILE_MANAGED_KEYS

    for key in PROFILE_MANAGED_KEYS:
        monkeypatch.delenv(key, raising=False)


def _testing_profile(root: Path, **kwargs: Any) -> Any:
    path = write_profile(root, environment="testing", **kwargs)
    return load_deployment_profile(path, environ={})


def _production_profile(root: Path, **kwargs: Any) -> Any:
    path = write_profile(root, environment="production", dev_login=False, **kwargs)
    return load_deployment_profile(path, environ={})


def _hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _row(
    connection: sqlite3.Connection, sql: str, parameters: tuple[Any, ...] = ()
) -> sqlite3.Row | None:
    connection.row_factory = sqlite3.Row
    return connection.execute(sql, parameters).fetchone()


def _populate_restore_source(connection: sqlite3.Connection) -> dict[str, int]:
    """Add realistic active/paused/queued state to one migrated database."""
    apply_full_fest_roster(connection)
    seed_message_chain(connection)
    add_proposal(connection, 1, description="restore marker")
    add_task(connection, 1, proposal_id=1, description="restore marker")
    pending = add_notification(
        connection,
        event_type="TASK_ASSIGNED",
        recipient_person_id=1,
        dedupe_key="restore:notification:pending",
        created_at=T0,
        task_id=1,
    )
    delivered = add_notification(
        connection,
        event_type="TASK_ASSIGNED",
        recipient_person_id=1,
        dedupe_key="restore:notification:delivered",
        created_at=T0,
        task_id=1,
    )
    connection.execute(
        "UPDATE notification SET delivery_state = 'SENT' WHERE id = ?",
        (delivered,),
    )
    connection.execute(
        "INSERT INTO auth_session (person_id, token_hash, issued_at, expires_at,"
        " revoked_at) VALUES (1, 'active-session-hash', ?, ?, NULL)",
        (T0, "2030-01-01T00:00:00+00:00"),
    )
    connection.execute(
        "INSERT INTO auth_session (person_id, token_hash, issued_at, expires_at,"
        " revoked_at) VALUES (1, 'already-revoked-hash', ?, ?,"
        " '2026-11-02T00:00:00+00:00')",
        (T0, "2030-01-01T00:00:00+00:00"),
    )
    connection.execute(
        "INSERT INTO push_endpoint (person_id, provider, token, active,"
        " created_at) VALUES (1, 'FCM', 'synthetic-token-active', 1, ?)",
        (T0,),
    )
    connection.execute(
        "INSERT INTO push_endpoint (person_id, provider, token, active,"
        " created_at) VALUES (1, 'FCM', 'synthetic-token-inactive', 0, ?)",
        (T0,),
    )
    connection.execute(
        "INSERT INTO otp_challenge (person_id, code_salt, code_hash, created_at,"
        " expires_at, consumed_at) VALUES (1, 'salt-a', 'hash-a', ?, ?, NULL)",
        (T0, "2030-01-01T00:00:00+00:00"),
    )
    connection.execute(
        "INSERT INTO otp_challenge (person_id, code_salt, code_hash, created_at,"
        " expires_at, consumed_at) VALUES (1, 'salt-b', 'hash-b', ?, ?,"
        " '2026-11-02T00:00:00+00:00')",
        (T0, "2030-01-01T00:00:00+00:00"),
    )
    connection.execute(
        "INSERT INTO discord_oauth_state (state_hash, person_id, created_at,"
        " expires_at, consumed_at) VALUES ('state-active', 1, ?, ?, NULL)",
        (T0, "2030-01-01T00:00:00+00:00"),
    )
    connection.execute(
        "INSERT INTO discord_oauth_state (state_hash, person_id, created_at,"
        " expires_at, consumed_at) VALUES ('state-consumed', 1, ?, ?,"
        " '2026-11-02T00:00:00+00:00')",
        (T0, "2030-01-01T00:00:00+00:00"),
    )
    connection.execute(
        "INSERT INTO system_control (name, paused, updated_at) VALUES"
        " ('PROCESSING', 1, ?), ('DELIVERY', 0, ?)",
        (T0, T0),
    )
    return {"pending": pending, "delivered": delivered}


def test_init_database_writes_identity_and_refuses_overwrite(tmp_path: Path) -> None:
    profile = _testing_profile(tmp_path / "testing")
    result = init_database(profile, now=T0)
    assert result.adopted is False
    assert result.edition_id == "asec-testing"
    assert result.environment == "testing"
    assert result.provenance == "synthetic"
    assert result.database == profile.database_path
    assert result.backup_path is None
    assert 51 in result.applied
    assert result.applied[-1] == 53
    assert result.applied == tuple(range(1, result.applied[-1] + 1))

    connection = connect(profile.database_path)
    try:
        identity = read_identity(connection)
        assert identity is not None
        assert identity.edition_id == "asec-testing"
        assert identity.environment == "testing"
        assert identity.provenance == "synthetic"
        assert identity.instance_id == result.instance_id
        check_profile_database(profile, identity)
        assert schema_is_current(connection)
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        connection.close()

    before = _hash(profile.database_path)
    with pytest.raises(LifecycleError) as error:
        init_database(profile)
    assert "already exists" in str(error.value)
    assert _hash(profile.database_path) == before


def test_staging_database_cannot_be_opened_by_production(tmp_path: Path) -> None:
    root = tmp_path / "staging"
    path = write_profile(root, environment="staging", festival_id="same-edition")
    staging = load_deployment_profile(path, environ={})
    init_database(staging)
    connection = connect(staging.database_path)
    try:
        identity = read_identity(connection)
        assert identity is not None
        assert identity.environment == "staging"
        assert identity.provenance == "real"
    finally:
        connection.close()

    production = _production_profile(root, festival_id="same-edition")
    with pytest.raises(LifecycleError, match="DATABASE_ENVIRONMENT_MISMATCH"):
        verify_profile_database(production.config, staging.database_path)


def test_adopt_legacy_takes_verified_backup_before_writing_identity(
    tmp_path: Path,
) -> None:
    profile = _production_profile(tmp_path / "legacy", festival_id="legacy-edition")
    profile.database_path.parent.mkdir(parents=True, exist_ok=True)
    connection = connect(profile.database_path)
    try:
        apply_migrations(connection)
        apply_full_fest_roster(connection)
        assert read_identity(connection) is None
    finally:
        connection.close()

    adopted = init_database(profile, adopt_legacy=True, now=T0)
    assert adopted.adopted is True
    assert adopted.backup_path is not None
    assert adopted.backup_path.is_file()
    assert adopted.backup_path.parent == profile.backup_directory

    # The backup was taken before the identity row was written.
    backup = sqlite3.connect(
        adopted.backup_path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True
    )
    try:
        backup.row_factory = sqlite3.Row
        assert read_identity(backup) is None
        assert int(backup.execute("SELECT COUNT(*) FROM person").fetchone()[0]) == 34
    finally:
        backup.close()

    connection = connect(profile.database_path)
    try:
        identity = read_identity(connection)
        assert identity is not None
        assert identity.edition_id == "legacy-edition"
        assert identity.instance_id == adopted.instance_id
        assert int(connection.execute("SELECT COUNT(*) FROM person").fetchone()[0]) == 34
    finally:
        connection.close()

    with pytest.raises(LifecycleError) as error:
        init_database(profile, adopt_legacy=True)
    assert "DATABASE_ALREADY_INITIALIZED" in str(error.value)
    with pytest.raises(LifecycleError) as error:
        init_database(_production_profile(tmp_path / "missing"), adopt_legacy=True)
    assert "does not exist" in str(error.value)


def test_adopt_legacy_failure_after_backup_never_relabels(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = _production_profile(tmp_path / "legacy-fail")
    profile.database_path.parent.mkdir(parents=True, exist_ok=True)
    connection = connect(profile.database_path)
    try:
        apply_migrations(connection)
        apply_full_fest_roster(connection)
    finally:
        connection.close()
    before = _hash(profile.database_path)

    def fail(connection: sqlite3.Connection) -> tuple[int, ...]:
        raise MigrationError("synthetic migration failure")

    monkeypatch.setattr("backend.lifecycle.apply_migrations", fail)
    with pytest.raises(LifecycleError) as error:
        init_database(profile, adopt_legacy=True)
    assert "nothing was relabeled" in str(error.value)
    assert _hash(profile.database_path) == before

    connection = connect(profile.database_path)
    try:
        assert read_identity(connection) is None
    finally:
        connection.close()
    backups = [
        path
        for path in profile.backup_directory.iterdir()
        if path.suffix == ".sqlite3"
    ]
    assert len(backups) == 1


def test_testing_profile_cannot_adopt_an_unidentified_database(tmp_path: Path) -> None:
    profile = _testing_profile(tmp_path / "legacy")
    profile.database_path.parent.mkdir(parents=True)
    connection = connect(profile.database_path)
    try:
        apply_migrations(connection)
    finally:
        connection.close()
    before = _hash(profile.database_path)
    with pytest.raises(LifecycleError, match="testing profiles cannot adopt"):
        init_database(profile, adopt_legacy=True)
    assert _hash(profile.database_path) == before


def test_import_restores_validates_and_sanitizes_a_new_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    profile = _production_profile(tmp_path / "edition-2027", festival_id="edition-2027")
    initial = init_database(profile, now=T0)
    connection = connect(profile.database_path)
    try:
        ids = _populate_restore_source(connection)
    finally:
        connection.close()
    assert ids["pending"] != ids["delivered"]

    backup = backup_database(profile.database_path, profile.backup_directory)
    assert backup.path is not None
    source = backup.path
    source_hash = _hash(source)
    destination = profile.root / "imported" / "restored.db"
    from backend.db.identity import sanitize_restored_database

    def sanitize_before_publish(connection: sqlite3.Connection, *, now: str) -> Any:
        assert not destination.exists()
        return sanitize_restored_database(connection, now=now)

    monkeypatch.setattr("backend.lifecycle.sanitize_restored_database", sanitize_before_publish)
    result = import_database(
        profile, source=source, destination=destination, now=IMPORT_NOW
    )

    assert result.destination == destination.resolve()
    assert result.edition_id == "edition-2027"
    assert result.environment == "production"
    assert result.provenance == "real"
    assert result.sessions_revoked == 1
    assert result.endpoints_deactivated == 1
    assert result.oauth_states_consumed == 1
    assert result.otp_challenges_consumed == 1
    assert result.delivery_paused is True
    assert _hash(source) == source_hash
    assert [path.name for path in destination.parent.iterdir()] == ["restored.db"]

    # The destination is sanitized, valid and carries the same identity.
    check = sqlite3.connect(
        destination.resolve().as_uri() + "?mode=ro&immutable=1", uri=True
    )
    check.row_factory = sqlite3.Row
    try:
        assert [tuple(row) for row in check.execute("PRAGMA integrity_check")] == [
            ("ok",)
        ]
        assert check.execute("PRAGMA foreign_key_check").fetchall() == []
        assert schema_is_current(check)
        identity = read_identity(check)
        assert identity is not None
        assert identity.instance_id != initial.instance_id
        check_profile_database(profile, identity)
        sessions = {
            str(row["token_hash"]): row["revoked_at"]
            for row in check.execute("SELECT token_hash, revoked_at FROM auth_session")
        }
        assert sessions == {
            "active-session-hash": IMPORT_NOW,
            "already-revoked-hash": "2026-11-02T00:00:00+00:00",
        }
        endpoints = {
            str(row["token"]): int(row["active"])
            for row in check.execute("SELECT token, active FROM push_endpoint")
        }
        assert endpoints == {
            "synthetic-token-active": 0,
            "synthetic-token-inactive": 0,
        }
        challenges = {
            str(row["code_salt"]): row["consumed_at"]
            for row in check.execute(
                "SELECT code_salt, consumed_at FROM otp_challenge"
            )
        }
        assert challenges == {
            "salt-a": IMPORT_NOW,
            "salt-b": "2026-11-02T00:00:00+00:00",
        }
        states = {
            str(row["state_hash"]): row["consumed_at"]
            for row in check.execute(
                "SELECT state_hash, consumed_at FROM discord_oauth_state"
            )
        }
        assert states == {
            "state-active": IMPORT_NOW,
            "state-consumed": "2026-11-02T00:00:00+00:00",
        }
        controls = {
            str(row["name"]): int(row["paused"])
            for row in check.execute("SELECT name, paused FROM system_control")
        }
        assert controls == {"PROCESSING": 1, "DELIVERY": 1}
        notifications = {
            int(row["id"]): str(row["delivery_state"])
            for row in check.execute("SELECT id, delivery_state FROM notification")
        }
        assert notifications == {
            ids["pending"]: "PENDING",
            ids["delivered"]: "SENT",
        }
    finally:
        check.close()

    # The source backup itself is untouched (still unsanitized and unchanged).
    source_check = sqlite3.connect(
        source.resolve().as_uri() + "?mode=ro&immutable=1", uri=True
    )
    source_check.row_factory = sqlite3.Row
    try:
        assert (
            source_check.execute(
                "SELECT revoked_at FROM auth_session WHERE token_hash = 'active-session-hash'"
            ).fetchone()["revoked_at"]
            is None
        )
        assert (
            source_check.execute(
                "SELECT paused FROM system_control WHERE name = 'DELIVERY'"
            ).fetchone()["paused"]
            == 0
        )
        assert source_check.execute(
            "SELECT COUNT(*) FROM push_endpoint WHERE active = 1"
        ).fetchone()[0] == 1
    finally:
        source_check.close()
    assert _hash(source) == source_hash

    # Importing to an existing destination is refused without touching it.
    destination_hash = _hash(destination)
    with pytest.raises(LifecycleError) as error:
        import_database(profile, source=source, destination=destination)
    assert "already exists" in str(error.value)
    assert _hash(destination) == destination_hash


def test_import_refuses_mismatched_identity_and_bad_sources(
    tmp_path: Path,
) -> None:
    production = _production_profile(tmp_path / "prod", festival_id="edition-2027")
    init_database(production)
    production_backup = backup_database(
        production.database_path, production.backup_directory
    )
    assert production_backup.path is not None
    source_hash = _hash(production_backup.path)

    tester = _testing_profile(tmp_path / "testing")
    create_testing_database(tester, now=T0)
    testing_backup = backup_database(tester.database_path, tester.backup_directory)
    assert testing_backup.path is not None

    target = production.root / "imported" / "mismatch.db"
    with pytest.raises(LifecycleError) as error:
        import_database(production, source=testing_backup.path, destination=target)
    assert str(error.value) == "DATABASE_EDITION_MISMATCH"
    assert not target.exists()
    assert list(target.parent.iterdir()) == []

    # The production destination cannot receive a different edition's backup.
    other = _production_profile(tmp_path / "other", festival_id="edition-2028")
    target = other.root / "imported" / "mismatch.db"
    with pytest.raises(LifecycleError) as error:
        import_database(
            other, source=production_backup.path, destination=target
        )
    assert str(error.value) == "DATABASE_EDITION_MISMATCH"
    assert not target.exists()
    assert _hash(production_backup.path) == source_hash

    garbage = tmp_path / "not-a-backup.sqlite3"
    garbage.write_bytes(b"this is not a sqlite database")
    target = production.root / "imported" / "garbage.db"
    with pytest.raises(LifecycleError) as error:
        import_database(production, source=garbage, destination=target)
    assert "verified restore failed" in str(error.value)
    assert not target.exists()

    missing = production.root / "imported" / "missing.db"
    with pytest.raises(LifecycleError) as error:
        import_database(
            production, source=tmp_path / "absent.sqlite3", destination=missing
        )
    assert "verified restore failed" in str(error.value)
    assert not missing.exists()


def test_reset_refuses_while_service_lock_held_and_checks_confirmation(
    tmp_path: Path,
) -> None:
    profile = _testing_profile(tmp_path / "testing")
    created = create_testing_database(profile, now=T0)
    original_instance = created.instance_id
    sentinel = profile.root / "data" / "unrelated.txt"
    sentinel.write_text("keep me", encoding="utf-8")
    unrelated_db = profile.root / "data" / "other.db"
    unrelated_db.write_bytes(b"unrelated database placeholder")
    unrelated_hash = _hash(unrelated_db)

    with service_lock(profile.database_path):
        with pytest.raises(LifecycleError) as error:
            reset_testing_database(profile, confirm="asec-testing")
        assert "in use" in str(error.value)
    for process_lock in (api_service_lock, delivery_lock):
        with process_lock(profile.database_path):
            with pytest.raises(LifecycleError, match="in use"):
                reset_testing_database(profile, confirm="asec-testing")
    assert unrelated_db.exists() and _hash(unrelated_db) == unrelated_hash

    with pytest.raises(LifecycleError) as error:
        reset_testing_database(profile, confirm="wrong-edition")
    assert "--confirm" in str(error.value)

    # A sentinel row proves the previous database is still the active one.
    connection = connect(profile.database_path)
    try:
        connection.execute(
            "INSERT INTO vertical (id, name) VALUES (99, 'Reset Sentinel')"
        )
        assert read_identity(connection).instance_id == original_instance
    finally:
        connection.close()

    reset = reset_testing_database(profile, confirm="asec-testing", now=T0)
    assert reset.instance_id != original_instance
    assert reset.people == 34
    assert reset.delivery_paused is False
    connection = connect(profile.database_path)
    try:
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM vertical WHERE id = 99"
            ).fetchone()[0]
            == 0
        )
        assert int(connection.execute("SELECT COUNT(*) FROM person").fetchone()[0]) == 34
        assert read_identity(connection).instance_id == reset.instance_id
        assert schema_is_current(connection)
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        connection.close()
    assert sentinel.read_text(encoding="utf-8") == "keep me"
    assert unrelated_db.exists() and _hash(unrelated_db) == unrelated_hash
    assert not [
        path
        for path in (profile.root / "data").iterdir()
        if ".tmp" in path.name
    ]
    assert database_status(profile)[0] is True


def test_reset_preparation_failure_preserves_previous_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = _testing_profile(tmp_path / "testing")
    created = create_testing_database(profile, now=T0)
    connection = connect(profile.database_path)
    try:
        connection.execute(
            "INSERT INTO vertical (id, name) VALUES (99, 'Sentinel')"
        )
    finally:
        connection.close()
    before = _hash(profile.database_path)

    def fail(*args: Any, **kwargs: Any) -> int:
        raise sqlite3.OperationalError("synthetic preparation failure")

    monkeypatch.setattr("backend.lifecycle._prepare_testing_replacement", fail)
    with pytest.raises(LifecycleError) as error:
        reset_testing_database(profile, confirm="asec-testing")
    assert "previous database preserved" in str(error.value)
    assert _hash(profile.database_path) == before
    connection = connect(profile.database_path)
    try:
        assert read_identity(connection).instance_id == created.instance_id
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM vertical WHERE id = 99"
            ).fetchone()[0]
            == 1
        )
    finally:
        connection.close()
    assert not [
        path for path in profile.database_path.parent.iterdir() if ".tmp" in path.name
    ]


def test_reset_checkpoint_busy_aborts_before_swapping(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = _testing_profile(tmp_path / "testing")
    created = create_testing_database(profile, now=T0)
    connection = connect(profile.database_path)
    try:
        connection.execute(
            "INSERT INTO vertical (id, name) VALUES (99, 'Sentinel')"
        )
    finally:
        connection.close()
    before = _hash(profile.database_path)

    real_connect = sqlite3.connect

    class _BusyCheckpoint:
        def __init__(self, inner: sqlite3.Connection) -> None:
            self._inner = inner

        def execute(self, sql: str, *args: Any) -> Any:
            if "wal_checkpoint" in sql.lower():
                return self
            return self._inner.execute(sql, *args)

        def fetchone(self) -> tuple[int, int, int]:
            return (1, 0, 0)

        def close(self) -> None:
            self._inner.close()

    def fake_connect(database: Any, *args: Any, **kwargs: Any) -> Any:
        inner = real_connect(database, *args, **kwargs)
        if str(database) == str(profile.database_path) and not kwargs.get("uri"):
            return _BusyCheckpoint(inner)
        return inner

    monkeypatch.setattr(sqlite3, "connect", fake_connect)
    with pytest.raises(LifecycleError) as error:
        reset_testing_database(profile, confirm="asec-testing")
    assert "could not checkpoint previous database" in str(error.value)
    assert "reset aborted" in str(error.value)
    assert _hash(profile.database_path) == before
    connection = connect(profile.database_path)
    try:
        assert read_identity(connection).instance_id == created.instance_id
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM vertical WHERE id = 99"
            ).fetchone()[0]
            == 1
        )
    finally:
        connection.close()
    assert not [
        path for path in profile.database_path.parent.iterdir() if ".tmp" in path.name
    ]


def test_reset_activation_failure_rolls_back_and_preserves_previous(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = _testing_profile(tmp_path / "testing")
    created = create_testing_database(profile, now=T0)
    connection = connect(profile.database_path)
    try:
        connection.execute(
            "INSERT INTO vertical (id, name) VALUES (99, 'Sentinel')"
        )
    finally:
        connection.close()
    original_verify = pytest.importorskip("backend.lifecycle")._verify_read_only
    calls = {"n": 0}

    def fail_after_publish(path: Path) -> None:
        if Path(path) == profile.database_path:
            calls["n"] += 1
            raise LifecycleError("synthetic activation verification failure")
        original_verify(path)

    monkeypatch.setattr("backend.lifecycle._verify_read_only", fail_after_publish)
    with pytest.raises(LifecycleError) as error:
        reset_testing_database(profile, confirm="asec-testing")
    assert "reset activation failed" in str(error.value)
    assert calls["n"] == 1
    assert profile.database_path.is_file()
    connection = connect(profile.database_path)
    try:
        assert read_identity(connection).instance_id == created.instance_id
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM vertical WHERE id = 99"
            ).fetchone()[0]
            == 1
        )
        assert int(connection.execute("SELECT COUNT(*) FROM person").fetchone()[0]) == 34
    finally:
        connection.close()
    assert database_status(profile)[0] is True
    assert not [
        path for path in profile.database_path.parent.iterdir() if ".tmp" in path.name
    ]


def test_reset_cleans_wal_and_shm_sidecars(tmp_path: Path) -> None:
    profile = _testing_profile(tmp_path / "testing")
    create_testing_database(profile, now=T0)
    database = profile.database_path
    connection = connect(database)
    try:
        connection.execute(
            "INSERT INTO vertical (id, name) VALUES (99, 'Sidecar Sentinel')"
        )
    finally:
        connection.close()
    # Create the stale -wal/-shm sidecars a read-only WAL open can leave behind.
    read_only = sqlite3.connect(
        database.resolve().as_uri() + "?mode=ro", uri=True
    )
    try:
        read_only.execute("SELECT COUNT(*) FROM person").fetchone()
    finally:
        read_only.close()
    assert database.with_name(database.name + "-wal").exists()
    assert database.with_name(database.name + "-shm").exists()

    reset = reset_testing_database(profile, confirm="asec-testing", now=T0)
    assert reset.people == 34
    check = sqlite3.connect(
        database.resolve().as_uri() + "?mode=ro&immutable=1", uri=True
    )
    try:
        assert check.execute(
            "SELECT COUNT(*) FROM vertical WHERE id = 99"
        ).fetchone()[0] == 0
        assert check.execute("SELECT COUNT(*) FROM person").fetchone()[0] == 34
        assert check.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
    finally:
        check.close()
    assert not database.with_name(database.name + "-wal").exists()
    assert not database.with_name(database.name + "-shm").exists()
    assert not [
        path for path in database.parent.iterdir() if ".tmp" in path.name
    ]


def test_cli_db_commands_and_backup_relative_destination(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "testing-cli"
    path = write_profile(root, environment="testing")
    profile = load_deployment_profile(path, environ={})

    code = main(["--profile", str(path), "db-init"])
    out = capsys.readouterr()
    assert code == 0, out.err
    assert "environment=testing provenance=synthetic" in out.out
    assert SYNTHETIC_HMAC_KEY not in out.out + out.err

    code = main(["--profile", str(path), "db-init"])
    out = capsys.readouterr()
    assert code == 1
    assert "already exists" in out.err

    code = main(["--profile", str(path), "db-status"])
    out = capsys.readouterr()
    assert code == 0, out.err
    assert "matches_profile=yes" in out.out
    assert "delivery_paused=no" in out.out
    assert SYNTHETIC_HMAC_KEY not in out.out + out.err

    code = main(["--profile", str(path), "backup", "--dest", "backups"])
    out = capsys.readouterr()
    assert code == 0, out.err
    assert "verified backup:" in out.out
    backups = [item for item in profile.backup_directory.glob("*.sqlite3")]
    assert len(backups) == 1
    assert str(profile.backup_directory) in out.out

    code = main(
        [
            "--profile",
            str(path),
            "db-import",
            "--from",
            "backups/" + backups[0].name,
            "--to",
            "imported/restored.db",
        ]
    )
    out = capsys.readouterr()
    assert code == 0, out.err
    imported = profile.root / "imported" / "restored.db"
    assert imported.is_file()
    assert "sessions_revoked=0" in out.out
    assert "delivery_paused=yes" in out.out
    assert SYNTHETIC_HMAC_KEY not in out.out + out.err

    code = main(["--profile", str(path), "db-reset", "--confirm", "asec-testing"])
    out = capsys.readouterr()
    assert code == 0, out.err
    assert "people=34" in out.out
    assert SYNTHETIC_HMAC_KEY not in out.out + out.err

    code = main(["--profile", str(path), "db-reset", "--confirm", "nope"])
    out = capsys.readouterr()
    assert code == 1
    assert "--confirm" in out.err

    assert main(["--profile", str(path), "db-status", "extra"]) == 2
    assert main(["--profile", str(path), "db-import"]) == 2
    assert main(["--profile", str(path), "db-reset"]) == 2
    assert main(["--profile", str(path), "db-init", "--unknown"]) == 2

    missing_root = tmp_path / "missing-db-cli"
    missing_path = write_profile(missing_root, environment="testing")
    code = main(["--profile", str(missing_path), "db-status"])
    out = capsys.readouterr()
    assert code == 1
    assert "exists=no" in out.out


def test_cli_adopt_legacy_and_output_redaction(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "legacy-cli"
    path = write_profile(root, environment="production")
    profile = load_deployment_profile(path, environ={})
    profile.database_path.parent.mkdir(parents=True, exist_ok=True)
    connection = connect(profile.database_path)
    try:
        apply_migrations(connection)
        apply_full_fest_roster(connection)
    finally:
        connection.close()

    code = main(["--profile", str(path), "db-init", "--adopt-legacy"])
    out = capsys.readouterr()
    assert code == 0, out.err
    assert "verified_backup=" in out.out
    assert "provenance=real" in out.out
    assert SYNTHETIC_HMAC_KEY not in out.out + out.err

    backups = list(profile.backup_directory.glob("*.sqlite3"))
    assert len(backups) == 1
    assert backups[0].is_file()
    code = main(["--profile", str(path), "db-init"])
    out = capsys.readouterr()
    assert code == 1
    assert "already exists" in out.err


def test_managed_backup_uses_profile_directory_and_rejects_database_mismatch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write_profile(tmp_path, festival_id="first", backup_directory="edition backups")
    profile = load_deployment_profile(path, environ={})
    init_database(profile)
    assert main(["--profile", str(path), "backup"]) == 0
    copies = list(profile.backup_directory.glob("*.sqlite3"))
    assert len(copies) == 1
    write_profile(tmp_path, festival_id="second", backup_directory="edition backups")
    assert main(["--profile", str(path), "backup"]) != 0
    assert "DATABASE_EDITION_MISMATCH" in capsys.readouterr().err
    assert list(profile.backup_directory.glob("*.sqlite3")) == copies
