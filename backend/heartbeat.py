"""Atomic process heartbeat files used by S9 readiness checks."""

from __future__ import annotations

import json
import math
import os
import tempfile
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

ProcessName = Literal["worker", "deliver"]


@dataclass(frozen=True)
class Heartbeat:
    timestamp: str
    interval_seconds: float


def get_heartbeat_path(database: str | Path, *, process: ProcessName) -> Path:
    """Return the S9 heartbeat path adjacent to the database file."""
    if process not in ("worker", "deliver"):
        raise ValueError("unknown heartbeat process")
    database_path = Path(database)
    return database_path.with_name(database_path.name + f".{process}.heartbeat")


def write_heartbeat(
    database: str | Path,
    *,
    process: ProcessName,
    timestamp: str,
    interval_seconds: float,
) -> None:
    """Atomically replace a timestamp/actual-interval heartbeat record.

    The unique temporary file is created in the target directory, so replace
    stays on one filesystem. Concurrent writers never share a temporary path;
    each publishes one complete record, with the last successful replacement
    winning.
    """
    record = _validated_record(timestamp, interval_seconds)
    target = get_heartbeat_path(database, process=process)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=target.parent
    )
    temporary = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(
                {
                    "timestamp": record.timestamp,
                    "interval_seconds": record.interval_seconds,
                },
                stream,
                separators=(",", ":"),
            )
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        for attempt in range(8):
            try:
                os.replace(temporary, target)
                break
            except PermissionError:
                if attempt == 7:
                    raise
                # Windows may briefly deny two concurrent atomic replacements
                # of the same destination. Retry the unique temp-file publish.
                time.sleep(0.01 * (attempt + 1))
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def read_heartbeat(database: str | Path, *, process: ProcessName) -> Heartbeat:
    """Read and validate one heartbeat; filesystem and shape errors propagate."""
    target = get_heartbeat_path(database, process=process)
    payload = json.loads(target.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or set(payload) != {
        "timestamp",
        "interval_seconds",
    }:
        raise ValueError("invalid heartbeat shape")
    timestamp = payload["timestamp"]
    interval = payload["interval_seconds"]
    if not isinstance(timestamp, str) or isinstance(interval, bool):
        raise ValueError("invalid heartbeat values")
    if not isinstance(interval, (int, float)):
        raise ValueError("invalid heartbeat interval")
    return _validated_record(timestamp, float(interval))


def _validated_record(timestamp: str, interval_seconds: float) -> Heartbeat:
    try:
        instant = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError("heartbeat timestamp must be ISO-8601") from error
    if instant.tzinfo is None or instant.utcoffset() != UTC.utcoffset(instant):
        raise ValueError("heartbeat timestamp must be UTC")
    if not math.isfinite(interval_seconds) or interval_seconds <= 0:
        raise ValueError("heartbeat interval must be finite and positive")
    return Heartbeat(
        timestamp=instant.astimezone(UTC).isoformat(),
        interval_seconds=interval_seconds,
    )
