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
    "DeliveryAlreadyRunning",
    "delivery_lock",
    "lock_path",
]

#: Paths locked by this process, so a second acquisition is refused even before
#: the platform-specific call, whose same-process behaviour varies.
_HELD: set[Path] = set()

_ERROR_ALREADY_EXISTS = 183


class DeliveryAlreadyRunning(Exception):
    """Another delivery process already owns the database lock."""


def lock_path(database: str | os.PathLike[str]) -> Path:
    """Return ``<database>.deliver.lock`` beside the resolved database."""
    resolved = Path(database).resolve()
    return resolved.with_name(resolved.name + ".deliver.lock")


def _acquire_posix(path: Path) -> Any:
    import fcntl

    handle = open(path, "a+b")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)  # type: ignore[attr-defined]
    except OSError:
        handle.close()
        raise DeliveryAlreadyRunning("delivery is already running") from None
    return handle


def _release_posix(handle: Any) -> None:
    try:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)  # type: ignore[attr-defined]
    except OSError:
        # Closing the handle releases the OS lock anyway.
        pass
    finally:
        handle.close()


def _acquire_windows(path: Path) -> Any:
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
    name = f"Local\\ASEC-deliver-{digest}"
    handle = kernel32.CreateMutexW(None, 0, name)
    if not handle:
        raise DeliveryAlreadyRunning("delivery is already running")
    if ctypes.get_last_error() == _ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        raise DeliveryAlreadyRunning("delivery is already running")
    return (kernel32, handle)


def _release_windows(resource: Any) -> None:
    kernel32, handle = resource
    kernel32.CloseHandle(handle)


@contextmanager
def delivery_lock(database: str | os.PathLike[str]) -> Iterator[Path]:
    """Hold the process-wide delivery lock for ``database``.

    Raises :class:`DeliveryAlreadyRunning` when another process owns the lock
    or this process already holds it. The marker file is created empty and is
    left in place; release happens on context exit, including Ctrl+C, and on
    process exit if the context never runs its ``finally``.
    """
    path = lock_path(database)
    if path in _HELD:
        raise DeliveryAlreadyRunning("delivery is already running")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(exist_ok=True)
    windows = sys.platform == "win32"
    resource = _acquire_windows(path) if windows else _acquire_posix(path)
    _HELD.add(path)
    try:
        yield path
    finally:
        _HELD.discard(path)
        if windows:
            _release_windows(resource)
        else:
            _release_posix(resource)
