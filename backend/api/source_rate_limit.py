"""Durable, atomic SQLite source-address rate-limit records."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta

from backend.db.connection import transaction

SOURCE_KINDS = frozenset({"OTP_REQUEST", "VERIFY"})


def consume_source_attempt(
    connection: sqlite3.Connection,
    *,
    address_hash: str,
    kind: str,
    attempted_at: str,
    limit: int,
    window_seconds: int,
    max_active_records: int = 100_000,
) -> bool:
    """Atomically reserve one attempt if below both per-source and table caps.

    Expired rows are removed in the same write transaction. The strict `<`
    cutoff matches the active-window query's inclusive `>=` boundary. Rejected
    attempts add no row, keeping a hot source from growing the table unbounded.
    """
    if kind not in SOURCE_KINDS:
        raise ValueError("unknown source rate-limit kind")
    if len(address_hash) != 64 or any(char not in "0123456789abcdef" for char in address_hash):
        raise ValueError("address_hash must be lowercase SHA-256 hex")
    if limit < 1 or window_seconds < 1 or max_active_records < 1:
        raise ValueError("source rate-limit settings must be positive")
    instant = datetime.fromisoformat(attempted_at.replace("Z", "+00:00"))
    if instant.tzinfo is None:
        raise ValueError("attempted_at must include a timezone")
    cutoff = (instant.astimezone(UTC) - timedelta(seconds=window_seconds)).isoformat()

    with transaction(connection):
        connection.execute(
            "DELETE FROM auth_source_attempt WHERE attempted_at < ?", (cutoff,)
        )
        current = int(
            connection.execute(
                "SELECT count(*) FROM auth_source_attempt"
                " WHERE address_hash = ? AND kind = ? AND attempted_at >= ?",
                (address_hash, kind, cutoff),
            ).fetchone()[0]
        )
        if current >= limit:
            return False
        active_records = int(
            connection.execute("SELECT count(*) FROM auth_source_attempt").fetchone()[0]
        )
        if active_records >= max_active_records:
            return False
        connection.execute(
            "INSERT INTO auth_source_attempt (address_hash, kind, attempted_at)"
            " VALUES (?, ?, ?)",
            (address_hash, kind, instant.astimezone(UTC).isoformat()),
        )
    return True
