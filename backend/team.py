"""Read-only team hierarchy for Heads and AHs (FR-UI-03/04, NFR-SEC-03).

The view is derived from the roster on every request, never from the token:
``person_vertical`` decides which AHs a Head may see, and ``person.reports_to``
decides whose volunteers an AH (or that AH's Head) may see. Only ``name`` and
``role`` leave this module; phone, email and roll-number data are never read.

Owner decision 2026-12-11: a Head's drill-down lists every active volunteer
reporting to the chosen AH, even when that volunteer belongs to another
vertical, and Admin is not admitted to the team view at all.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from backend.authorization import record_denial

REASON_NOT_VERTICAL = "NOT_VERTICAL"
REASON_NOT_AH = "NOT_AH"

OPERATION_TEAM_READ = "TEAM_READ"
OPERATION_TEAM_MEMBERS_READ = "TEAM_MEMBERS_READ"
SUBJECT_TYPE_PERSON = "PERSON"


class TeamError(Exception):
    """Base class for team-view failures."""


class TeamAuthorizationError(TeamError):
    """The caller may not read the team it asked for."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


@dataclass(frozen=True)
class TeamMember:
    """One row of the read-only hierarchy: name and role only."""

    person_id: int
    name: str
    role: str


@dataclass(frozen=True)
class TeamView:
    """The members the caller may see at one level of the hierarchy."""

    members: tuple[TeamMember, ...]


def _role(connection: sqlite3.Connection, person_id: int) -> str:
    row = connection.execute(
        "SELECT role FROM person WHERE id = ?", (person_id,)
    ).fetchone()
    return "" if row is None else str(row["role"]).strip()


def _vertical_ids(
    connection: sqlite3.Connection, person_id: int
) -> frozenset[int]:
    rows = connection.execute(
        "SELECT vertical_id FROM person_vertical WHERE person_id = ?",
        (person_id,),
    ).fetchall()
    return frozenset(int(row["vertical_id"]) for row in rows)


def _members(
    connection: sqlite3.Connection, sql: str, parameters: tuple[object, ...]
) -> TeamView:
    rows = connection.execute(sql, parameters).fetchall()
    return TeamView(
        members=tuple(
            TeamMember(
                person_id=int(row["id"]),
                name=str(row["name"]),
                role=str(row["role"]),
            )
            for row in rows
        )
    )


def team_overview(
    connection: sqlite3.Connection, *, actor_person_id: int
) -> TeamView:
    """A Head's own-vertical AHs, or an AH's own direct volunteer reports."""
    role = _role(connection, actor_person_id)
    if role == "Head":
        return _members(
            connection,
            "SELECT DISTINCT p.id, p.name, p.role FROM person AS p"
            " JOIN person_vertical AS pv ON pv.person_id = p.id"
            " WHERE p.active = 1 AND lower(trim(p.role)) = 'ah'"
            " AND p.id != ? AND pv.vertical_id IN ("
            " SELECT vertical_id FROM person_vertical WHERE person_id = ?)"
            " ORDER BY p.id",
            (actor_person_id, actor_person_id),
        )
    if role == "AH":
        return _members(
            connection,
            "SELECT p.id, p.name, p.role FROM person AS p"
            " WHERE p.active = 1 AND p.reports_to = ?"
            " AND lower(trim(p.role)) = 'volunteer' ORDER BY p.id",
            (actor_person_id,),
        )
    _deny(connection, actor_person_id, OPERATION_TEAM_READ, None, REASON_NOT_VERTICAL)
    raise TeamAuthorizationError(REASON_NOT_VERTICAL)


def team_members(
    connection: sqlite3.Connection,
    *,
    actor_person_id: int,
    ah_person_id: int,
) -> TeamView:
    """One own-vertical AH's volunteers, for a Head's drill-down."""
    if _role(connection, actor_person_id) != "Head":
        _deny(
            connection,
            actor_person_id,
            OPERATION_TEAM_MEMBERS_READ,
            ah_person_id,
            REASON_NOT_VERTICAL,
        )
        raise TeamAuthorizationError(REASON_NOT_VERTICAL)

    target = connection.execute(
        "SELECT id, role, active FROM person WHERE id = ?", (ah_person_id,)
    ).fetchone()
    if (
        target is None
        or int(target["active"]) != 1
        or str(target["role"]).strip().lower() != "ah"
    ):
        _deny(
            connection,
            actor_person_id,
            OPERATION_TEAM_MEMBERS_READ,
            ah_person_id,
            REASON_NOT_AH,
        )
        raise TeamAuthorizationError(REASON_NOT_AH)

    head_verticals = _vertical_ids(connection, actor_person_id)
    if not (_vertical_ids(connection, ah_person_id) & head_verticals):
        _deny(
            connection,
            actor_person_id,
            OPERATION_TEAM_MEMBERS_READ,
            ah_person_id,
            REASON_NOT_VERTICAL,
        )
        raise TeamAuthorizationError(REASON_NOT_VERTICAL)

    return _members(
        connection,
        "SELECT p.id, p.name, p.role FROM person AS p"
        " WHERE p.active = 1 AND p.reports_to = ?"
        " AND lower(trim(p.role)) = 'volunteer' ORDER BY p.id",
        (ah_person_id,),
    )


def _deny(
    connection: sqlite3.Connection,
    actor_person_id: int,
    operation: str,
    subject_id: int | None,
    reason: str,
) -> None:
    record_denial(
        connection,
        actor_person_id=actor_person_id,
        operation=operation,
        subject_type=SUBJECT_TYPE_PERSON,
        subject_id=subject_id,
        reason=reason,
    )
