"""Safe, local SQLite backup and restore operations for the S10 CLI."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
import threading
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

_NAME = re.compile(r"^asec-backup-(\d{8}T\d{12}Z)-([0-9a-f]{8})\.sqlite3$")
_MANIFEST = "manifest.json"
_LOCK = ".asec-backup.lock"
_REPO = Path(__file__).resolve().parents[1]
_LOCAL_LOCK_GUARD = threading.Lock()
_LOCAL_LOCKS: dict[str, threading.Lock] = {}


class BackupError(Exception):
    """A backup, verification, retention, or restore operation was unsafe."""


@dataclass(frozen=True)
class BackupResult:
    path: Path | None
    pruned: tuple[Path, ...] = ()
    would_prune: tuple[Path, ...] = ()


def _table_counts(connection: sqlite3.Connection) -> dict[str, int]:
    names = [
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
    ]
    result: dict[str, int] = {}
    for name in names:
        quoted = name.replace('"', '""')
        result[name] = int(connection.execute(f'SELECT count(*) FROM "{quoted}"').fetchone()[0])
    return result


def _readonly_uri(path: Path) -> str:
    """Open a closed database copy read-only without creating WAL sidecars."""
    uri = path.resolve().as_uri() + "?mode=ro"
    wal = path.with_name(path.name + "-wal")
    shm = path.with_name(path.name + "-shm")
    if not wal.exists() and not shm.exists():
        uri += "&immutable=1"
    return uri


def _remove_sidecars(path: Path) -> None:
    for suffix in ("-wal", "-shm"):
        try:
            path.with_name(path.name + suffix).unlink()
        except OSError:
            pass


def _verify(path: Path, expected: dict[str, int] | None = None) -> dict[str, int]:
    if not path.is_file():
        raise BackupError("database copy is missing")
    connection = sqlite3.connect(_readonly_uri(path), uri=True)
    try:
        checks = [str(row[0]) for row in connection.execute("PRAGMA integrity_check")]
        if checks != ["ok"]:
            raise BackupError("database integrity check failed")
        counts = _table_counts(connection)
        if expected is not None and counts != expected:
            raise BackupError("database table row counts do not match the source")
        return counts
    except sqlite3.Error as error:
        raise BackupError("database verification failed") from error
    finally:
        connection.close()


@contextmanager
def _directory_lock(directory: Path) -> Iterator[None]:
    directory.mkdir(parents=True, exist_ok=True)
    key = os.path.normcase(str(directory.resolve()))
    with _LOCAL_LOCK_GUARD:
        local_lock = _LOCAL_LOCKS.setdefault(key, threading.Lock())
    local_lock.acquire()
    marker = directory / _LOCK
    try:
        handle = marker.open("a+b")
    except BaseException:
        local_lock.release()
        raise
    try:
        handle.seek(0)
        if marker.stat().st_size == 0:
            handle.write(b"\0")
            handle.flush()
        handle.seek(0)
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        yield
    finally:
        if sys.platform == "win32":
            import msvcrt

            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        handle.close()
        local_lock.release()


def _load_manifest(directory: Path) -> list[str]:
    path = directory / _MANIFEST
    if path.is_symlink():
        raise BackupError("backup manifest is invalid or inconsistent; pruning disabled")
    if not path.exists():
        matching = [p.name for p in directory.iterdir() if _NAME.fullmatch(p.name)]
        if matching:
            raise BackupError("backup manifest is missing or inconsistent; pruning disabled")
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        names = raw["backups"]
        if raw != {"version": 1, "backups": names} or not isinstance(names, list):
            raise ValueError
        if any(not isinstance(name, str) or not _NAME.fullmatch(name) for name in names):
            raise ValueError
        if len(set(names)) != len(names):
            raise ValueError
        matching_paths = [p for p in directory.iterdir() if _NAME.fullmatch(p.name)]
        on_disk = {p.name for p in matching_paths}
        if (
            on_disk != set(names)
            or any(
                not (directory / name).is_file() or (directory / name).is_symlink()
                for name in names
            )
        ):
            raise ValueError
        return names
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as error:
        raise BackupError("backup manifest is invalid or inconsistent; pruning disabled") from error


def _write_manifest(directory: Path, names: list[str]) -> None:
    temporary = directory / f".{_MANIFEST}.{uuid.uuid4().hex}.tmp"
    try:
        with temporary.open("x", encoding="utf-8", newline="\n") as stream:
            json.dump({"version": 1, "backups": sorted(names)}, stream, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, directory / _MANIFEST)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def _publish_no_replace(temporary: Path, target: Path) -> None:
    # Windows rename is atomic and refuses an existing destination; POSIX link
    # gives the same no-clobber guarantee where rename would replace it.
    if sys.platform == "win32":
        os.rename(temporary, target)
    else:
        os.link(temporary, target)
        temporary.unlink()


def _resolved_source(path: str | Path) -> Path:
    source = Path(path).resolve(strict=True)
    if not source.is_file():
        raise BackupError("database path must be a file")
    return source


def backup_database(
    database: str | Path,
    destination: str | Path,
    *,
    keep: int | None = None,
    dry_run: bool = False,
) -> BackupResult:
    """Create a verified online snapshot and optionally prune owned old copies."""
    source = _resolved_source(database)
    target_dir = Path(destination).resolve()
    try:
        target_dir.relative_to(_REPO)
    except ValueError:
        pass
    else:
        raise BackupError("backup destination must be outside the repository")
    if keep is not None and (
        isinstance(keep, bool) or not isinstance(keep, int) or keep < 1
    ):
        raise BackupError("--keep must be a positive integer")
    if dry_run:
        if not target_dir.is_dir():
            return BackupResult(None)
        names = _load_manifest(target_dir)
        ordered = sorted(names, reverse=True)
        would_prune = ordered[keep:] if keep is not None else []
        return BackupResult(
            None, would_prune=tuple(target_dir / name for name in would_prune)
        )

    with _directory_lock(target_dir):
        names = _load_manifest(target_dir)
        latest = max(
            (
                match.group(1)
                for item in names
                if (match := _NAME.fullmatch(item)) is not None
            ),
            default="",
        )
        current = datetime.now(UTC)
        if latest:
            latest_time = datetime.strptime(latest, "%Y%m%dT%H%M%S%fZ").replace(tzinfo=UTC)
            current = max(current, latest_time + timedelta(microseconds=1))
        timestamp = current.strftime("%Y%m%dT%H%M%S%fZ")
        name = f"asec-backup-{timestamp}-{uuid.uuid4().hex[:8]}.sqlite3"
        final = target_dir / name
        temporary = target_dir / f".{name}.{uuid.uuid4().hex}.tmp"
        source_conn: sqlite3.Connection | None = None
        target_conn: sqlite3.Connection | None = None
        try:
            uri = source.as_uri() + "?mode=ro"
            source_conn = sqlite3.connect(uri, uri=True, timeout=5)
            source_conn.execute("BEGIN")
            expected = _table_counts(source_conn)
            target_conn = sqlite3.connect(temporary)
            source_conn.backup(target_conn)
            target_conn.close()
            target_conn = None
            _verify(temporary, expected)
            _publish_no_replace(temporary, final)
            names.append(name)
            _write_manifest(target_dir, names)
            pruned: list[Path] = []
            if keep is not None:
                ordered = sorted(names, reverse=True)
                removed = ordered[keep:]
                for old in removed:
                    (target_dir / old).unlink()
                    pruned.append(target_dir / old)
                if removed:
                    _write_manifest(target_dir, ordered[:keep])
            return BackupResult(final, tuple(pruned))
        except BackupError:
            raise
        except (OSError, sqlite3.Error) as error:
            raise BackupError("backup operation failed; live database was not modified") from error
        finally:
            if target_conn is not None:
                target_conn.close()
            if source_conn is not None:
                source_conn.rollback()
                source_conn.close()
            try:
                temporary.unlink()
            except FileNotFoundError:
                pass
            # A published file without a manifest entry is deliberately retained;
            # the mismatch disables future pruning until operator reconciliation.


def restore_database(
    backup: str | Path,
    target: str | Path,
    *,
    prepare: Callable[[Path], None] | None = None,
) -> Path:
    """Verify and atomically publish a restored copy to a new path."""
    source = Path(backup).resolve(strict=True)
    _verify(source)
    requested = Path(target)
    if requested.exists() or requested.is_symlink():
        raise BackupError("restore target already exists")
    destination = requested.parent.resolve() / requested.name
    if destination.exists() or destination.is_symlink():
        raise BackupError("restore target already exists")
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.parent / f".{destination.name}.{uuid.uuid4().hex}.tmp"
    source_conn: sqlite3.Connection | None = None
    target_conn: sqlite3.Connection | None = None
    try:
        source_conn = sqlite3.connect(_readonly_uri(source), uri=True, timeout=5)
        target_conn = sqlite3.connect(temporary)
        source_conn.backup(target_conn)
        target_conn.close()
        target_conn = None
        counts = _verify(source)
        _verify(temporary, counts)
        if prepare is not None:
            prepare(temporary)
            _verify(temporary)
        _remove_sidecars(temporary)
        _publish_no_replace(temporary, destination)
        return destination
    except BackupError:
        raise
    except (OSError, sqlite3.Error) as error:
        raise BackupError("restore failed; no existing target was overwritten") from error
    finally:
        if target_conn is not None:
            target_conn.close()
        if source_conn is not None:
            source_conn.close()
        for leftover in (temporary,):
            try:
                leftover.unlink()
            except FileNotFoundError:
                pass
        _remove_sidecars(temporary)
