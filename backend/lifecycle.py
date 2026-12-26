"""Database lifecycle commands for managed deployments (Slice B).

These helpers implement ``db-init``, ``db-status``, ``db-import`` and the
testing-only ``db-reset``. They reuse :mod:`backend.backup` for verified
snapshots/restores, the SQLite online-backup API, the process service lock,
and persistent database identity rows. All error messages are sanitized codes
or fixed sentences; no secret or roster value is printed.
"""

from __future__ import annotations

import os
import sqlite3
import uuid
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from backend.backup import BackupError, backup_database, restore_database
from backend.config import Config
from backend.db.connection import connect
from backend.db.identity import (
    DeploymentIdentity,
    IdentityError,
    RestorationReport,
    check_profile_database,
    read_identity,
    sanitize_restored_database,
    write_identity,
)
from backend.db.migrations import (
    MigrationError,
    apply_migrations,
    pending_migrations,
    schema_is_current,
)
from backend.delivery_lock import ServiceAlreadyRunning, service_lock
from backend.deployment import (
    ENVIRONMENT_TESTING,
    DeploymentProfile,
    profile_expectation,
    require_firebase_verifier,
)
from backend.roster import RosterError, apply_full_fest_roster


class LifecycleError(Exception):
    """A sanitized lifecycle command failure."""


@dataclass(frozen=True)
class InitResult:
    database: Path
    edition_id: str
    environment: str
    provenance: str
    instance_id: str
    applied: tuple[int, ...]
    adopted: bool
    backup_path: Path | None = None


@dataclass(frozen=True)
class ImportResult:
    destination: Path
    edition_id: str
    environment: str
    provenance: str
    sessions_revoked: int
    endpoints_deactivated: int
    oauth_states_consumed: int
    otp_challenges_consumed: int
    delivery_paused: bool


@dataclass(frozen=True)
class ResetResult:
    database: Path
    edition_id: str
    instance_id: str
    people: int
    delivery_paused: bool = False


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _read_only(path: Path) -> sqlite3.Connection:
    uri = path.resolve().as_uri() + "?mode=ro"
    # Opening a WAL database read-only can create -wal/-shm sidecars. Treat a
    # quiescent database (no sidecars) as immutable so read-only diagnostics
    # never leave files behind; if sidecars exist read through them normally.
    if not _has_sidecars(path):
        uri += "&immutable=1"
    connection = sqlite3.connect(uri, uri=True, timeout=5)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only = ON")
    return connection


def _has_sidecars(database: Path) -> bool:
    return any(path.exists() for path in _sidecars(database))


def _verify_read_only(path: Path) -> None:
    """Verify integrity, foreign keys and schema currency on a copy."""
    connection = _read_only(path)
    try:
        integrity = [str(row[0]) for row in connection.execute("PRAGMA integrity_check")]
        if integrity != ["ok"]:
            raise LifecycleError("database integrity check failed")
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise LifecycleError("database foreign key check failed")
        if not schema_is_current(connection):
            raise LifecycleError("database schema is not current")
    except sqlite3.Error as error:
        raise LifecycleError("database verification failed") from error
    finally:
        connection.close()


def _identity_or_none(connection: sqlite3.Connection) -> DeploymentIdentity | None:
    try:
        return read_identity(connection)
    except sqlite3.Error:
        return None


def verify_profile_database(
    config: Config,
    database: Path,
    *,
    require_verifier: bool = False,
) -> DeploymentIdentity:
    """Validate a managed profile's database before binding or delivering.

    A non-profile Config is left untouched and returns a synthetic-valued
    identity only when the file has none (used for legacy commands). Profile
    configs must have a current schema and an identity matching the profile.
    """
    expectation = profile_expectation(config)
    if expectation is None:
        raise LifecycleError("not a managed deployment profile")
    if require_verifier and expectation.environment != ENVIRONMENT_TESTING:
        try:
            require_firebase_verifier()
        except Exception as error:
            raise LifecycleError(str(error)) from error
    if not database.is_file():
        raise LifecycleError("database does not exist")
    try:
        connection = _read_only(database)
    except sqlite3.Error as error:
        raise LifecycleError("database could not be opened") from error
    try:
        if not schema_is_current(connection):
            raise LifecycleError(
                "database schema is not current; run migrate or initialize"
            )
        identity = read_identity(connection)
        check_profile_database(expectation, identity)
        if identity is None:  # pragma: no cover - checker refuses missing
            raise LifecycleError("DATABASE_IDENTITY_MISSING")
        return identity
    except IdentityError as error:
        raise LifecycleError(error.code) from error
    except MigrationError as error:
        raise LifecycleError("database migration history is invalid") from error
    finally:
        connection.close()


def init_database(
    profile: DeploymentProfile,
    *,
    adopt_legacy: bool = False,
    now: str | None = None,
) -> InitResult:
    """Initialize a new database identity, or adopt a legacy DB after backup."""
    database = profile.database_path
    stamp = _utc_now() if now is None else now

    if adopt_legacy:
        if profile.environment == ENVIRONMENT_TESTING:
            raise LifecycleError("testing profiles cannot adopt an unidentified database")
        if not database.is_file():
            raise LifecycleError("legacy database does not exist")
        try:
            probe = _read_only(database)
            try:
                existing = _identity_or_none(probe)
            finally:
                probe.close()
        except sqlite3.Error as error:
            raise LifecycleError("legacy database could not be read") from error
        if existing is not None:
            raise LifecycleError("DATABASE_ALREADY_INITIALIZED")
        try:
            backup = backup_database(database, profile.backup_directory)
        except Exception as error:  # backup errors are sanitized
            raise LifecycleError("verified backup before adoption failed") from error
        if backup.path is None:
            raise LifecycleError("verified backup was not published")
        connection: sqlite3.Connection | None = None
        try:
            connection = connect(database)
            applied = apply_migrations(connection)
            identity = write_identity(
                connection,
                edition_id=profile.festival_id,
                environment=profile.environment,
                provenance=profile.provenance,
                now=stamp,
            )
            violations = connection.execute("PRAGMA foreign_key_check").fetchall()
            if violations:
                raise LifecycleError("database foreign key check failed")
        except (IdentityError, MigrationError, sqlite3.Error) as error:
            raise LifecycleError(
                "legacy adoption failed after verified backup; nothing was relabeled"
            ) from error
        finally:
            if connection is not None:
                connection.close()
        return InitResult(
            database=database,
            edition_id=identity.edition_id,
            environment=identity.environment,
            provenance=identity.provenance,
            instance_id=identity.instance_id,
            applied=tuple(applied),
            adopted=True,
            backup_path=backup.path,
        )

    if database.exists() or database.is_symlink():
        raise LifecycleError("database already exists; refusing to overwrite it")
    database.parent.mkdir(parents=True, exist_ok=True)
    created = False
    connection = None
    try:
        connection = connect(database)
        created = True
        applied = apply_migrations(connection)
        identity = write_identity(
            connection,
            edition_id=profile.festival_id,
            environment=profile.environment,
            provenance=profile.provenance,
            now=stamp,
        )
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise LifecycleError("database foreign key check failed")
    except (IdentityError, MigrationError, OSError, sqlite3.Error) as error:
        if connection is not None:
            connection.close()
            connection = None
        if created:
            _remove_database_files(database)
            for sidecar in _sidecars(database):
                _unlink(sidecar)
        raise LifecycleError("database initialization failed") from error
    finally:
        if connection is not None:
            connection.close()
    return InitResult(
        database=database,
        edition_id=identity.edition_id,
        environment=identity.environment,
        provenance=identity.provenance,
        instance_id=identity.instance_id,
        applied=tuple(applied),
        adopted=False,
    )


def database_status(profile: DeploymentProfile) -> tuple[bool, dict[str, object]]:
    """Read-only status snapshot; returns (ok, details)."""
    database = profile.database_path
    details: dict[str, object] = {
        "database": str(database),
        "exists": database.is_file(),
    }
    if not database.is_file():
        details["error"] = "DATABASE_MISSING"
        return False, details
    connection: sqlite3.Connection | None = None
    try:
        connection = _read_only(database)
        try:
            pending = pending_migrations(connection)
            current = schema_is_current(connection)
            details["pending_migrations"] = len(pending)
        except MigrationError:
            details["pending_migrations"] = -1
            current = False
        details["schema_current"] = current
        identity: DeploymentIdentity | None = None
        if current:
            try:
                identity = read_identity(connection)
            except IdentityError:
                details["identity"] = "INVALID"
        if identity is not None:
            details["identity"] = {
                "edition_id": identity.edition_id,
                "environment": identity.environment,
                "provenance": identity.provenance,
                "instance_id": identity.instance_id,
            }
            try:
                check_profile_database(profile, identity)
                details["matches_profile"] = True
            except IdentityError as error:
                details["matches_profile"] = False
                details["mismatch"] = error.code
        else:
            details["matches_profile"] = False
            details["mismatch"] = "DATABASE_IDENTITY_MISSING"
        try:
            row = connection.execute(
                "SELECT paused FROM system_control WHERE name = 'DELIVERY'"
            ).fetchone()
            details["delivery_paused"] = row is not None and int(row["paused"]) == 1
        except sqlite3.Error:
            details["delivery_paused"] = None
        ok = bool(current) and bool(details.get("matches_profile"))
        return ok, details
    except sqlite3.Error:
        details["error"] = "DATABASE_UNREADABLE"
        return False, details
    finally:
        if connection is not None:
            connection.close()


def import_database(
    profile: DeploymentProfile,
    *,
    source: Path,
    destination: Path,
    now: str | None = None,
) -> ImportResult:
    """Restore a verified backup to a new path, validate and sanitize it."""
    stamp = _utc_now() if now is None else now
    if destination.exists() or destination.is_symlink():
        raise LifecycleError("destination already exists; refusing to overwrite it")
    report: RestorationReport | None = None

    def prepare(candidate: Path) -> None:
        nonlocal report
        _verify_read_only(candidate)
        with closing(connect(candidate)) as connection:
            check_profile_database(profile, read_identity(connection))
            report = sanitize_restored_database(connection, now=stamp)
            if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise LifecycleError("database foreign key check failed")

    try:
        restored = restore_database(source, destination, prepare=prepare)
    except IdentityError as error:
        raise LifecycleError(error.code) from error
    except (BackupError, MigrationError, OSError, sqlite3.Error) as error:
        raise LifecycleError("verified restore failed; no target was created") from error
    if report is None:
        raise LifecycleError("restore did not return a safety report")
    return ImportResult(
        destination=restored,
        edition_id=profile.festival_id,
        environment=profile.environment,
        provenance=profile.provenance,
        sessions_revoked=report.sessions_revoked,
        endpoints_deactivated=report.endpoints_deactivated,
        oauth_states_consumed=report.oauth_states_consumed,
        otp_challenges_consumed=report.otp_challenges_consumed,
        delivery_paused=report.delivery_paused,
    )


def _sidecars(database: Path) -> tuple[Path, Path]:
    return (
        database.with_name(database.name + "-wal"),
        database.with_name(database.name + "-shm"),
    )


def _unlink(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        pass
    except OSError:
        pass


def _remove_database_files(database: Path) -> None:
    _unlink(database)
    for sidecar in _sidecars(database):
        _unlink(sidecar)


def _prepare_testing_replacement(
    target: Path,
    *,
    profile: DeploymentProfile,
    now: str,
) -> int:
    """Create, migrate, identify and populate the replacement test database."""
    connection: sqlite3.Connection | None = None
    try:
        connection = connect(target)
        apply_migrations(connection)
        write_identity(
            connection,
            edition_id=profile.festival_id,
            environment="testing",
            provenance="synthetic",
            now=now,
        )
        report = apply_full_fest_roster(connection)
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise LifecycleError("replacement foreign key check failed")
        count_row = connection.execute(
            "SELECT COUNT(*) AS n FROM person"
        ).fetchone()
        people = 0 if count_row is None else int(count_row["n"])
        if people != len(report.rows):
            raise LifecycleError("replacement roster verification failed")
        return people
    finally:
        if connection is not None:
            connection.close()


def create_testing_database(
    profile: DeploymentProfile,
    *,
    replace_existing: bool = False,
    now: str | None = None,
) -> ResetResult:
    """Create a fresh synthetic testing database (optionally replacing one).

    An existing database is replaced only when its persistent identity proves
    it is synthetic testing for this same profile edition, and only while the
    service lock is held. A failed replacement leaves the previous database
    in place (see :func:`_reset_under_lock`).
    """
    if profile.environment != "testing":
        raise LifecycleError("testing database creation requires a testing profile")
    database = profile.database_path
    stamp = _utc_now() if now is None else now
    exists = database.exists() or database.is_symlink()
    if exists:
        if not database.is_file():
            raise LifecycleError("existing database path is not a regular file")
        if not replace_existing:
            raise LifecycleError("database already exists; refusing to overwrite it")
        try:
            probe = _read_only(database)
            try:
                existing = read_identity(probe)
            finally:
                probe.close()
        except (sqlite3.Error, IdentityError) as error:
            raise LifecycleError(
                "refusing to replace a database that is not synthetic testing"
            ) from error
        if (
            existing is None
            or existing.environment != "testing"
            or existing.provenance != "synthetic"
            or existing.edition_id != profile.festival_id
        ):
            raise LifecycleError(
                "refusing to replace a database that is not synthetic testing"
            )
        try:
            with service_lock(database):
                return _reset_under_lock(profile, database=database, stamp=stamp)
        except ServiceAlreadyRunning as error:
            raise LifecycleError(
                "database is in use by a running ASEC API or delivery process"
            ) from error

    database.parent.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex
    temporary = database.with_name(f".{database.name}.{token}.init.tmp")
    try:
        with service_lock(database):
            try:
                people = _prepare_testing_replacement(
                    temporary, profile=profile, now=stamp
                )
                _verify_read_only(temporary)
                probe = _read_only(temporary)
                try:
                    identity = read_identity(probe)
                finally:
                    probe.close()
                if identity is None:
                    raise LifecycleError("replacement identity is missing")
            except (IdentityError, MigrationError, RosterError, OSError, sqlite3.Error) as error:
                raise LifecycleError("testing database initialization failed") from error
            for sidecar in _sidecars(temporary):
                _unlink(sidecar)
            if database.exists() or database.is_symlink():
                raise LifecycleError(
                    "database appeared while initializing; refusing to overwrite it"
                )
            published_now = False
            try:
                os.replace(temporary, database)
                published_now = True
                _verify_read_only(database)
                check = _read_only(database)
                try:
                    published = read_identity(check)
                    check_profile_database(profile, published)
                finally:
                    check.close()
            except (IdentityError, LifecycleError, OSError, sqlite3.Error) as error:
                if published_now:
                    _remove_database_files(database)
                raise LifecycleError(
                    "testing database publication failed; no database was created"
                ) from error
            return ResetResult(
                database=database,
                edition_id=profile.festival_id,
                instance_id=identity.instance_id,
                people=people,
                delivery_paused=False,
            )
    except ServiceAlreadyRunning as error:
        raise LifecycleError(
            "database is in use by a running ASEC API or delivery process"
        ) from error
    finally:
        _remove_database_files(temporary)


def reset_testing_database(
    profile: DeploymentProfile,
    *,
    confirm: str,
    now: str | None = None,
) -> ResetResult:
    """Recreate a clean synthetic testing database, preserving old on failure."""
    if profile.environment != "testing":
        raise LifecycleError("db-reset is allowed only for a testing profile")
    if confirm != profile.festival_id:
        raise LifecycleError(
            "--confirm must exactly match the testing festival edition id"
        )
    database = profile.database_path
    if not database.is_file():
        raise LifecycleError("testing database does not exist")
    stamp = _utc_now() if now is None else now
    try:
        probe = _read_only(database)
        try:
            existing = read_identity(probe)
            pending = pending_migrations(probe)
        finally:
            probe.close()
    except sqlite3.Error as error:
        raise LifecycleError("testing database could not be read") from error
    except MigrationError as error:
        raise LifecycleError("testing database migration history is invalid") from error
    if (
        existing is None
        or existing.environment != "testing"
        or existing.provenance != "synthetic"
        or existing.edition_id != profile.festival_id
    ):
        raise LifecycleError("refusing to reset a database that is not synthetic testing")
    if pending:
        raise LifecycleError(
            "testing database has pending migrations; migrate before reset"
        )

    try:
        with service_lock(database):
            return _reset_under_lock(profile, database=database, stamp=stamp)
    except ServiceAlreadyRunning as error:
        raise LifecycleError(
            "database is in use by a running ASEC API or delivery process"
        ) from error


def _reset_under_lock(
    profile: DeploymentProfile, *, database: Path, stamp: str
) -> ResetResult:
    token = uuid.uuid4().hex
    temporary = database.with_name(f".{database.name}.{token}.reset.tmp")
    previous = database.with_name(f".{database.name}.{token}.previous.tmp")
    people = 0
    activated = False
    try:
        # 1. Prepare and fully verify the replacement before touching the old DB.
        try:
            people = _prepare_testing_replacement(
                temporary, profile=profile, now=stamp
            )
            _verify_read_only(temporary)
            probe = _read_only(temporary)
            try:
                identity = read_identity(probe)
            finally:
                probe.close()
            if identity is None:
                raise LifecycleError("replacement identity is missing")
        except (IdentityError, MigrationError, RosterError, OSError, sqlite3.Error) as error:
            raise LifecycleError(
                "replacement preparation failed; previous database preserved"
            ) from error
        except LifecycleError:
            raise

        # 2. Fold any WAL into the old database, then remove only its sidecars.
        try:
            old = sqlite3.connect(str(database), timeout=5)
            try:
                row = old.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            finally:
                old.close()
        except sqlite3.Error as error:
            raise LifecycleError(
                "could not checkpoint previous database; reset aborted"
            ) from error
        if row is not None and int(row[0]) != 0:
            raise LifecycleError(
                "could not checkpoint previous database; reset aborted"
            )
        for sidecar in _sidecars(database):
            _unlink(sidecar)
        for sidecar in _sidecars(temporary):
            _unlink(sidecar)

        # 3. Swap with rollback: move old aside, publish replacement, verify.
        try:
            if database.exists():
                os.replace(database, previous)
            try:
                os.replace(temporary, database)
                activated = True
                _verify_read_only(database)
                check = _read_only(database)
                try:
                    new_identity = read_identity(check)
                    check_profile_database(profile, new_identity)
                finally:
                    check.close()
            except (IdentityError, LifecycleError, OSError, sqlite3.Error) as error:
                # Roll back to the previous database file.
                if activated:
                    _remove_database_files(database)
                    activated = False
                if previous.exists():
                    os.replace(previous, database)
                raise LifecycleError(
                    "reset activation failed; previous database preserved"
                ) from error
            if previous.exists():
                _unlink(previous)
        except OSError as error:
            if previous.exists() and not database.exists():
                try:
                    os.replace(previous, database)
                except OSError:
                    pass
            raise LifecycleError(
                "reset activation failed; previous database preserved"
            ) from error
        return ResetResult(
            database=database,
            edition_id=profile.festival_id,
            instance_id=identity.instance_id,
            people=people,
            delivery_paused=False,
        )
    finally:
        _remove_database_files(temporary)
        if previous.exists():
            # Only remove the backup-of-old file after successful activation;
            # otherwise try to restore it (best effort) and leave it in place
            # so no previous data is ever silently deleted.
            if activated and database.exists():
                _unlink(previous)
