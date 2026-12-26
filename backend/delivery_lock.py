"""The single-process delivery lock (FR-NOT-04, NFR-REL-01).

Exactly one process may drain the notification queue: two delivery workers
could both claim a row before either writes its outcome and send it twice. The
lock is an OS-level lock tied to the resolved database path, so it is released
automatically when the process exits — including after Ctrl+C or a crash — and
no migration or table row is needed.

``<database>.deliver.lock`` is created as an empty marker beside the database
and is safe to read. On Windows the exclusion uses a named mutex (a byte-range
file lock would make the marker unreadable); elsewhere it uses ``flock`` on the
marker. A second acquisition from this process is refused by an in-memory set
before the OS call, so the refusal is deterministic on every platform.

The first send is at-most-once across processes; a crash after the provider
accepts a message but before the attempt is recorded still leaves the row
``SENDING`` and the next process reports it as a lost send (the documented
at-least-once caveat). The lock only prevents two live drainers at once.
"""

from __future__ import annotations

import hashlib
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

__all__ = [
    "CleanupAlreadyRunning",
    "DeliveryAlreadyRunning",
    "ServiceAlreadyRunning",
    "WorkerAlreadyRunning",
    "api_service_lock",
    "cleanup_lock",
    "delivery_lock",
    "lock_path",
    "service_lock",
    "worker_lock",
]

#: Paths locked by this process, so a second acquisition is refused even before
#: the platform-specific call, whose same-process behaviour varies.
_HELD: set[Path] = set()

_ERROR_ALREADY_EXISTS = 183


class DeliveryAlreadyRunning(Exception):
    """Another delivery process already owns the database lock."""


class WorkerAlreadyRunning(Exception):
    """Another live worker process already owns the database lock."""


class CleanupAlreadyRunning(Exception):
    """Another cleanup process already owns the database lock."""


class ServiceAlreadyRunning(Exception):
    """Another ASEC API or delivery process already uses the database."""


def lock_path(
    database: str | os.PathLike[str], *, suffix: str = ".deliver.lock"
) -> Path:
    """Return ``<database><suffix>`` beside the resolved database."""
    resolved = Path(database).resolve()
    return resolved.with_name(resolved.name + suffix)


if sys.platform == "win32":

    def _acquire(
        path: Path,
        *,
        mutex_prefix: str = "ASEC-deliver",
        error_cls: type[Exception] = DeliveryAlreadyRunning,
    ) -> Any:
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        kernel32.CreateMutexW.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_wchar_p,
        ]
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_int
        digest = hashlib.sha256(
            os.path.normcase(str(path)).encode("utf-8")
        ).hexdigest()
        name = f"Global\\{mutex_prefix}-{digest}"
        handle = kernel32.CreateMutexW(None, 0, name)
        if not handle:
            raise error_cls("process is already running")
        if ctypes.get_last_error() == _ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(handle)
            raise error_cls("process is already running")
        return (kernel32, handle)


    def _release(resource: Any) -> None:
        kernel32, handle = resource
        kernel32.CloseHandle(handle)

else:

    def _acquire(
        path: Path,
        *,
        mutex_prefix: str = "ASEC-deliver",
        error_cls: type[Exception] = DeliveryAlreadyRunning,
    ) -> Any:
        import fcntl

        del mutex_prefix
        handle = open(path, "a+b")
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            raise error_cls("process is already running") from None
        return handle


    def _release(handle: Any) -> None:
        try:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            # Closing the handle releases the OS lock anyway.
            pass
        finally:
            handle.close()


@contextmanager
def _process_lock(
    database: str | os.PathLike[str],
    *,
    suffix: str,
    mutex_prefix: str,
    error_cls: type[Exception],
) -> Iterator[Path]:
    path = lock_path(database, suffix=suffix)
    if path in _HELD:
        raise error_cls("process is already running")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(exist_ok=True)
    resource = _acquire(path, mutex_prefix=mutex_prefix, error_cls=error_cls)
    _HELD.add(path)
    try:
        yield path
    finally:
        _HELD.discard(path)
        _release(resource)


@contextmanager
def delivery_lock(database: str | os.PathLike[str]) -> Iterator[Path]:
    """Hold the process-wide delivery lock for ``database``."""
    with _process_lock(
        database,
        suffix=".deliver.lock",
        mutex_prefix="ASEC-deliver",
        error_cls=DeliveryAlreadyRunning,
    ) as path:
        yield path


@contextmanager
def worker_lock(database: str | os.PathLike[str]) -> Iterator[Path]:
    """Hold the process-wide live-worker lock for ``database``."""
    with _process_lock(
        database,
        suffix=".worker.lock",
        mutex_prefix="ASEC-worker",
        error_cls=WorkerAlreadyRunning,
    ) as path:
        yield path


@contextmanager
def api_service_lock(database: str | os.PathLike[str]) -> Iterator[Path]:
    """Hold the API process lock without blocking notification delivery."""
    with _process_lock(
        database,
        suffix=".service.lock",
        mutex_prefix="ASEC-service",
        error_cls=ServiceAlreadyRunning,
    ) as path:
        yield path


@contextmanager
def service_lock(database: str | os.PathLike[str]) -> Iterator[Path]:
    """Exclude live API, delivery and worker processes during maintenance."""
    try:
        with api_service_lock(database) as path, delivery_lock(database), worker_lock(database):
            yield path
    except (DeliveryAlreadyRunning, WorkerAlreadyRunning) as error:
        raise ServiceAlreadyRunning("a service process is already running") from error


@contextmanager
def cleanup_lock(database: str | os.PathLike[str]) -> Iterator[Path]:
    """Hold the process-wide cleanup lock for ``database``."""
    with _process_lock(
        database,
        suffix=".cleanup.lock",
        mutex_prefix="ASEC-cleanup",
        error_cls=CleanupAlreadyRunning,
    ) as path:
        yield path
