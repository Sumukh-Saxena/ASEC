"""Admin and festival read models (W4/S1b; NFR-REL-06, NFR-SEC-03).

These are the only statements behind the Admin read routes. Each one is a
bounded, newest-first page over an existing ledger table, and each one selects
an explicit column list: the raw ``processing_attempt.error`` text is reduced to
``has_error`` because that column may carry a provider string and this API never
returns free-text diagnostics (NFR-SEC-01, EIR-02).

Admin list reads are read-only. The FCO AH lookup is the deliberate exception:
it records actor, vertical and time in a dedicated access table, never contact
data, before returning the selected vertical's active AH contacts.
"""

from __future__ import annotations

import hashlib
import sqlite3
from typing import Any

from backend.db.connection import transaction
from backend.visibility import CONTACT_FIELD, festival_contact_fields

#: The ledger rows a page of denials may contain.
_DENIAL_COLUMNS = (
    "id, actor_person_id, operation, subject_type, subject_id, reason,"
    " attempted_at"
)

#: The attempt columns that are safe to expose; ``error`` is not one of them.
_ATTEMPT_COLUMNS = (
    "id, stage, bucket_id, model_id, model_version, config_version,"
    " started_at, finished_at, outcome, error"
)


def denials_page(
    connection: sqlite3.Connection, *, limit: int, offset: int = 0
) -> tuple[dict[str, Any], ...]:
    """The newest recorded denials, newest first, as plain dicts."""
    rows = connection.execute(
        f"SELECT {_DENIAL_COLUMNS} FROM authorization_denial"
        " ORDER BY id DESC LIMIT ? OFFSET ?",
        (limit, offset),
    ).fetchall()
    return tuple(
        {
            "id": int(row["id"]),
            "actor_person_id": (
                None if row["actor_person_id"] is None else int(row["actor_person_id"])
            ),
            "operation": str(row["operation"]),
            "subject_type": str(row["subject_type"]),
            "subject_id": None if row["subject_id"] is None else int(row["subject_id"]),
            "reason": str(row["reason"]),
            "attempted_at": str(row["attempted_at"]),
        }
        for row in rows
    )


def attempts_page(
    connection: sqlite3.Connection, *, limit: int, offset: int = 0
) -> tuple[dict[str, Any], ...]:
    """The newest processing attempts, newest first, without the error text."""
    rows = connection.execute(
        f"SELECT {_ATTEMPT_COLUMNS} FROM processing_attempt"
        " ORDER BY id DESC LIMIT ? OFFSET ?",
        (limit, offset),
    ).fetchall()
    return tuple(
        {
            "id": int(row["id"]),
            "stage": str(row["stage"]),
            "bucket_id": int(row["bucket_id"]),
            "model_id": None if row["model_id"] is None else str(row["model_id"]),
            "model_version": (
                None if row["model_version"] is None else str(row["model_version"])
            ),
            "config_version": (
                None if row["config_version"] is None else str(row["config_version"])
            ),
            "started_at": str(row["started_at"]),
            "finished_at": (
                None if row["finished_at"] is None else str(row["finished_at"])
            ),
            "outcome": str(row["outcome"]),
            "has_error": row["error"] is not None,
        }
        for row in rows
    )


def _roll_number_index(
    connection: sqlite3.Connection,
) -> dict[str, tuple[int, str]]:
    """Map SHA-256(roll number) to ``(person_id, roll_number)``.

    ``auth_attempt`` stores only the hash (the roster lookup key), so the
    Admin read joins in Python. The hash is the same unsalted SHA-256 the auth
    service writes; no code, token or attempt reason beyond the outcome class
    is returned.
    """
    index: dict[str, tuple[int, str]] = {}
    for row in connection.execute(
        "SELECT id, roll_number FROM person WHERE roll_number IS NOT NULL"
    ).fetchall():
        roll_number = str(row["roll_number"])
        canonical = roll_number.strip().casefold()
        index[hashlib.sha256(canonical.encode("utf-8")).hexdigest()] = (
            int(row["id"]),
            roll_number,
        )
    return index


def otp_deliveries_page(
    connection: sqlite3.Connection, *, limit: int, offset: int = 0
) -> tuple[dict[str, Any], ...]:
    """Newest OTP delivery outcomes, newest first, never the code.

    ``outcome`` is the sanitised class recorded by :func:`backend.auth._deliver`
    (SENT, DM_CLOSED, USER_NOT_FOUND, RATE_LIMITED, BOT_AUTH_FAILED,
    TRANSPORT_ERROR or HTTP_<n>). A row whose roster person is no longer
    present keeps ``None`` for both identity fields.
    """
    rows = connection.execute(
        "SELECT id, roll_number_hash, attempted_at, reason FROM auth_attempt"
        " WHERE kind = 'OTP_DELIVERY'"
        " ORDER BY id DESC LIMIT ? OFFSET ?",
        (limit, offset),
    ).fetchall()
    index = _roll_number_index(connection)
    deliveries: list[dict[str, Any]] = []
    for row in rows:
        person = index.get(str(row["roll_number_hash"]))
        deliveries.append(
            {
                "id": int(row["id"]),
                "person_id": None if person is None else person[0],
                "roll_number": None if person is None else person[1],
                "outcome": None if row["reason"] is None else str(row["reason"]),
                "attempted_at": str(row["attempted_at"]),
            }
        )
    return tuple(deliveries)



def fco_ah_contacts(
    connection: sqlite3.Connection,
    *,
    actor_person_id: int,
    actor_role: str,
    vertical_id: int,
    looked_up_at: str,
) -> tuple[dict[str, object], ...] | None:
    """Audit and return active AH contacts for exactly one selected vertical.

    ``None`` means the vertical does not exist; no access row is written in
    that case. The route matrix separately restricts the endpoint to FCO.
    """
    if festival_contact_fields(actor_role, "AH").isdisjoint({CONTACT_FIELD}):
        return None
    with transaction(connection):
        exists = connection.execute(
            "SELECT 1 FROM vertical WHERE id = ?", (vertical_id,)
        ).fetchone()
        if exists is None:
            return None
        rows = connection.execute(
            "SELECT id, name, role, phone FROM person"
            " WHERE active = 1 AND lower(trim(role)) = 'ah'"
            " AND EXISTS (SELECT 1 FROM person_vertical AS pv"
            " WHERE pv.person_id = person.id AND pv.vertical_id = ?)"
            " ORDER BY id",
            (vertical_id,),
        ).fetchall()
        contacts = tuple(
            {
                "person_id": int(row["id"]),
                "name": str(row["name"]),
                "phone": str(row["phone"]),
            }
            for row in rows
        )
        connection.execute(
            "INSERT INTO fco_ah_contact_lookup"
            " (actor_person_id, vertical_id, looked_up_at) VALUES (?, ?, ?)",
            (actor_person_id, vertical_id, looked_up_at),
        )
    return contacts
