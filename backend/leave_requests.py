"""Volunteer vertical leave requests (Slice 4; OD-F-7, FR-ROS-07).

* A volunteer may request to leave one of their verticals.
* The request is blocked while the volunteer has unfinished work in that vertical.
* The volunteer's AH in that vertical (``person_vertical.reports_to``) is
  notified and is the sole decider.
* Approval is also blocked while unfinished work remains in that vertical; on
  approval, the volunteer is removed using
  :func:`backend.volunteer_roster.remove_volunteer_from_vertical` (so session
  revocation and deactivation if no vertical remains work identically).
* Decline leaves membership unchanged.
* If membership is removed by any other route, pending requests are closed.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from backend import volunteer_roster
from backend.authorization import record_denial
from backend.db.connection import transaction

REASON_NOT_VOLUNTEER = "NOT_VOLUNTEER"
REASON_NOT_OWNER = "NOT_OWNER"
REASON_NOT_IN_VERTICAL = "NOT_IN_VERTICAL"
REASON_NOT_FOUND = "NOT_FOUND"
REASON_UNFINISHED_TASKS = "UNFINISHED_TASKS"
REASON_ALREADY_PENDING = "ALREADY_PENDING"
REASON_ALREADY_DECIDED = "ALREADY_DECIDED"
REASON_INVALID_DECISION = "INVALID_DECISION"
REASON_NO_MANAGER = "NO_MANAGER"


class LeaveRequestError(Exception):
    def __init__(self, reason: str, message: str | None = None) -> None:
        self.reason = reason
        self.message = message or reason
        super().__init__(self.message)


class LeaveRequestAuthorizationError(LeaveRequestError):
    pass


class LeaveRequestConflictError(LeaveRequestError):
    pass


class LeaveRequestNotFoundError(LeaveRequestError):
    pass


class LeaveRequestValidationError(LeaveRequestError):
    pass


@dataclass(frozen=True)
class LeaveRequestView:
    id: int
    person_id: int
    person_name: str
    vertical_id: int
    vertical_name: str
    manager_id: int
    status: str
    reason: str | None
    requested_at: str
    decided_by: int | None
    decided_at: str | None
    decision_note: str | None


def _has_unfinished_tasks(
    connection: sqlite3.Connection, person_id: int, vertical_id: int
) -> bool:
    row = connection.execute(
        "WITH assignments AS ("
        " SELECT task_id, person_id, NULL AS vertical_id, work_status, agreement, cancelled"
        " FROM task_assignee UNION ALL"
        " SELECT task_id, delegated_to_person_id, vertical_id, work_status, agreement, cancelled"
        " FROM task_delegation)"
        " SELECT 1 FROM assignments AS a"
        " JOIN task AS t ON t.id = a.task_id"
        " WHERE a.person_id = ? AND a.cancelled = 0"
        " AND a.work_status != 'COMPLETED' AND a.agreement != 'DENIED'"
        " AND t.cancellation = 'ACTIVE'"
        " AND COALESCE(a.vertical_id, t.responsible_vertical_id, t.source_vertical_id) = ?"
        " LIMIT 1",
        (person_id, vertical_id),
    ).fetchone()
    return row is not None


def _fetch_view(
    connection: sqlite3.Connection, request_id: int
) -> LeaveRequestView | None:
    row = connection.execute(
        "SELECT lr.*, p.name AS person_name, v.name AS vertical_name"
        " FROM vertical_leave_request AS lr"
        " JOIN person AS p ON p.id = lr.person_id"
        " JOIN vertical AS v ON v.id = lr.vertical_id"
        " WHERE lr.id = ?",
        (request_id,),
    ).fetchone()
    if row is None:
        return None
    return _row_to_view(row)


def _row_to_view(row: sqlite3.Row) -> LeaveRequestView:
    return LeaveRequestView(
        id=int(row["id"]),
        person_id=int(row["person_id"]),
        person_name=str(row["person_name"]),
        vertical_id=int(row["vertical_id"]),
        vertical_name=str(row["vertical_name"]),
        manager_id=int(row["manager_id"]),
        status=str(row["status"]),
        reason=None if row["reason"] is None else str(row["reason"]),
        requested_at=str(row["requested_at"]),
        decided_by=None if row["decided_by"] is None else int(row["decided_by"]),
        decided_at=None if row["decided_at"] is None else str(row["decided_at"]),
        decision_note=(
            None if row["decision_note"] is None else str(row["decision_note"])
        ),
    )


def _notify(
    connection: sqlite3.Connection,
    *,
    recipient_person_id: int,
    event_type: str,
    leave_request_id: int,
    now: str,
    dedupe_key: str,
) -> None:
    connection.execute(
        "INSERT OR IGNORE INTO notification"
        " (event_type, recipient_person_id, dedupe_key, leave_request_id,"
        "  delivery_state, created_at)"
        " VALUES (?, ?, ?, ?, 'PENDING', ?)",
        (event_type, recipient_person_id, dedupe_key, leave_request_id, now),
    )


def create_leave_request(
    connection: sqlite3.Connection,
    *,
    actor_person_id: int,
    vertical_id: int,
    reason: str | None,
    now: str,
) -> LeaveRequestView:
    """Volunteer requests to leave one vertical."""
    clean_reason = None if reason is None or reason.strip() == "" else reason.strip()
    with transaction(connection):
        actor = connection.execute(
            "SELECT id, name, role, active FROM person WHERE id = ?",
            (actor_person_id,),
        ).fetchone()
        if (
            actor is None
            or int(actor["active"]) != 1
            or str(actor["role"]).strip() != "Volunteer"
        ):
            record_denial(
                connection,
                actor_person_id=actor_person_id,
                operation="LEAVE_REQUEST_CREATE",
                subject_type="VERTICAL",
                subject_id=vertical_id,
                reason=REASON_NOT_VOLUNTEER,
            )
            raise LeaveRequestAuthorizationError(REASON_NOT_VOLUNTEER)

        edge = connection.execute(
            "SELECT reports_to FROM person_vertical"
            " WHERE person_id = ? AND vertical_id = ?",
            (actor_person_id, vertical_id),
        ).fetchone()
        if edge is None:
            raise LeaveRequestConflictError(
                REASON_NOT_IN_VERTICAL,
                "You do not belong to this vertical.",
            )
        if edge["reports_to"] is None:
            raise LeaveRequestConflictError(
                REASON_NO_MANAGER,
                "No AH manager is assigned for this vertical.",
            )
        manager_id = int(edge["reports_to"])

        if _has_unfinished_tasks(connection, actor_person_id, vertical_id):
            raise LeaveRequestConflictError(
                REASON_UNFINISHED_TASKS,
                "Finish or be unassigned from your unfinished tasks in this vertical first.",
            )

        existing = connection.execute(
            "SELECT id FROM vertical_leave_request"
            " WHERE person_id = ? AND vertical_id = ? AND status = 'PENDING'",
            (actor_person_id, vertical_id),
        ).fetchone()
        if existing is not None:
            raise LeaveRequestConflictError(
                REASON_ALREADY_PENDING,
                "You already have a pending leave request for this vertical.",
            )

        cursor = connection.execute(
            "INSERT INTO vertical_leave_request"
            " (person_id, vertical_id, manager_id, status, reason, requested_at)"
            " VALUES (?, ?, ?, 'PENDING', ?, ?)",
            (actor_person_id, vertical_id, manager_id, clean_reason, now),
        )
        request_id = int(cursor.lastrowid)  # type: ignore[arg-type]

        _notify(
            connection,
            recipient_person_id=manager_id,
            event_type="LEAVE_REQUEST_CREATED",
            leave_request_id=request_id,
            now=now,
            dedupe_key=f"leave-req:{request_id}:{manager_id}",
        )
        view = _fetch_view(connection, request_id)
        if view is None:  # pragma: no cover
            raise LeaveRequestNotFoundError(REASON_NOT_FOUND)
        return view


def list_leave_requests(
    connection: sqlite3.Connection,
    *,
    actor_person_id: int,
) -> tuple[LeaveRequestView, ...]:
    """Volunteers see their own requests; AHs see requests awaiting their decision."""
    actor = connection.execute(
        "SELECT role, active FROM person WHERE id = ?",
        (actor_person_id,),
    ).fetchone()
    if actor is None or int(actor["active"]) != 1:
        raise LeaveRequestAuthorizationError(REASON_NOT_OWNER)
    role = str(actor["role"]).strip()
    if role == "Volunteer":
        rows = connection.execute(
            "SELECT lr.*, p.name AS person_name, v.name AS vertical_name"
            " FROM vertical_leave_request AS lr"
            " JOIN person AS p ON p.id = lr.person_id"
            " JOIN vertical AS v ON v.id = lr.vertical_id"
            " WHERE lr.person_id = ?"
            " ORDER BY lr.id DESC",
            (actor_person_id,),
        ).fetchall()
    elif role == "AH":
        rows = connection.execute(
            "SELECT lr.*, p.name AS person_name, v.name AS vertical_name"
            " FROM vertical_leave_request AS lr"
            " JOIN person AS p ON p.id = lr.person_id"
            " JOIN vertical AS v ON v.id = lr.vertical_id"
            " WHERE lr.manager_id = ? AND lr.status = 'PENDING'"
            " ORDER BY lr.id ASC",
            (actor_person_id,),
        ).fetchall()
    else:
        raise LeaveRequestAuthorizationError(REASON_NOT_OWNER)
    return tuple(_row_to_view(row) for row in rows)


def decide_leave_request(
    connection: sqlite3.Connection,
    *,
    actor_person_id: int,
    request_id: int,
    decision: str,
    note: str | None,
    now: str,
) -> LeaveRequestView:
    """Only the volunteer's AH in that vertical may approve or decline."""
    clean_decision = decision.strip().upper()
    if clean_decision not in ("APPROVED", "DECLINED"):
        raise LeaveRequestValidationError(
            REASON_INVALID_DECISION,
            "Decision must be APPROVED or DECLINED.",
        )
    clean_note = None if note is None or note.strip() == "" else note.strip()

    with transaction(connection):
        req = connection.execute(
            "SELECT * FROM vertical_leave_request WHERE id = ?",
            (request_id,),
        ).fetchone()
        if req is None:
            raise LeaveRequestNotFoundError(REASON_NOT_FOUND)
        if str(req["status"]) != "PENDING":
            raise LeaveRequestConflictError(
                REASON_ALREADY_DECIDED,
                "This leave request is no longer pending.",
            )

        person_id = int(req["person_id"])
        vertical_id = int(req["vertical_id"])
        manager_id = int(req["manager_id"])

        if actor_person_id != manager_id:
            record_denial(
                connection,
                actor_person_id=actor_person_id,
                operation="LEAVE_REQUEST_DECIDE",
                subject_type="PERSON",
                subject_id=person_id,
                reason=REASON_NOT_OWNER,
            )
            raise LeaveRequestAuthorizationError(REASON_NOT_OWNER)

        edge = connection.execute(
            "SELECT reports_to FROM person_vertical"
            " WHERE person_id = ? AND vertical_id = ?",
            (person_id, vertical_id),
        ).fetchone()
        if edge is None:
            connection.execute(
                "UPDATE vertical_leave_request"
                " SET status = 'CLOSED', decided_by = ?, decided_at = ?,"
                "     decision_note = 'Membership already removed'"
                " WHERE id = ?",
                (actor_person_id, now, request_id),
            )
            view = _fetch_view(connection, request_id)
            if view is None:  # pragma: no cover
                raise LeaveRequestNotFoundError(REASON_NOT_FOUND)
            return view

        if edge["reports_to"] is None or int(edge["reports_to"]) != actor_person_id:
            raise LeaveRequestAuthorizationError(REASON_NOT_OWNER)

        if clean_decision == "APPROVED":
            if _has_unfinished_tasks(connection, person_id, vertical_id):
                raise LeaveRequestConflictError(
                    REASON_UNFINISHED_TASKS,
                    "Cannot approve while the volunteer has unfinished tasks in this vertical.",
                )
            connection.execute(
                "UPDATE vertical_leave_request"
                " SET status = 'APPROVED', decided_by = ?, decided_at = ?, decision_note = ?"
                " WHERE id = ?",
                (actor_person_id, now, clean_note, request_id),
            )
            volunteer_roster.remove_volunteer_from_vertical(
                connection,
                actor_person_id=actor_person_id,
                person_id=person_id,
                vertical_id=vertical_id,
                now=now,
            )
        else:
            connection.execute(
                "UPDATE vertical_leave_request"
                " SET status = 'DECLINED', decided_by = ?, decided_at = ?, decision_note = ?"
                " WHERE id = ?",
                (actor_person_id, now, clean_note, request_id),
            )

        _notify(
            connection,
            recipient_person_id=person_id,
            event_type="LEAVE_REQUEST_DECIDED",
            leave_request_id=request_id,
            now=now,
            dedupe_key=f"leave-dec:{request_id}:{person_id}",
        )
        view = _fetch_view(connection, request_id)
        if view is None:  # pragma: no cover
            raise LeaveRequestNotFoundError(REASON_NOT_FOUND)
        return view
