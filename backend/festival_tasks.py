"""Festival-level task compatibility adapter (S2c) over the canonical task system.

Feature scope: SPEC §§4.1 item 6, 4.5, 4.6, 5.8; SRS FR-AUT-01/02/04/06,
FR-TSK-11, FR-NOT-01/04/05.

Festival tasks are canonical ``task`` rows with ``task_type = 'FESTIVAL'``,
no vertical ids, ``origin = 'MANUAL'`` and an explicit single assignee.
The legacy HTTP surface and response shape remain as a compatibility adapter;
no legacy ``festival_task`` table exists after migration 0053. All writes go
through the canonical task/task_assignee/task_history/notification tables and
each mutation runs in one ``BEGIN IMMEDIATE`` transaction with conditional
updates so completion racing cancellation has exactly one winner.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from backend import review, tasks
from backend.authorization import (
    AuthorizationError,
    record_denial,
    require_active_actor,
)
from backend.db.connection import transaction

OPERATION_FESTIVAL_TASK_CREATE = "FESTIVAL_TASK_CREATE"
OPERATION_FESTIVAL_TASK_LIST_ASSIGNED_BY = "FESTIVAL_TASK_LIST_ASSIGNED_BY"
OPERATION_FESTIVAL_TASK_LIST_ASSIGNED_TO = "FESTIVAL_TASK_LIST_ASSIGNED_TO"
OPERATION_FESTIVAL_TASK_STATUS = "FESTIVAL_TASK_STATUS"
OPERATION_FESTIVAL_TASK_CANCEL = "FESTIVAL_TASK_CANCEL"
OPERATION_FESTIVAL_TASK_ASSIGNEES = "FESTIVAL_TASK_ASSIGNEES"

SUBJECT_TYPE_FESTIVAL_TASK = "FESTIVAL_TASK"

STATUS_NOT_STARTED = "NOT_STARTED"
STATUS_IN_PROGRESS = "IN_PROGRESS"
STATUS_COMPLETED = "COMPLETED"
STATUS_CANCELLED = "CANCELLED"
FESTIVAL_TASK_STATUSES = (
    STATUS_NOT_STARTED,
    STATUS_IN_PROGRESS,
    STATUS_COMPLETED,
    STATUS_CANCELLED,
)
_ASSIGNEE_ROLES = frozenset({"head", "fco"})

REASON_NOT_FC = "NOT_FC"
REASON_NOT_ASSIGNEE = "NOT_ASSIGNEE"
REASON_NOT_ASSIGNER = "NOT_ASSIGNER"
REASON_INVALID_ASSIGNEE = "INVALID_ASSIGNEE"
REASON_ASSIGNEE_NOT_FOUND = "ASSIGNEE_NOT_FOUND"
REASON_ASSIGNEE_INACTIVE = "ASSIGNEE_INACTIVE"
REASON_SELF_ASSIGNMENT = "SELF_ASSIGNMENT"
REASON_DESCRIPTION_REQUIRED = "DESCRIPTION_REQUIRED"
REASON_REASON_BLANK = "CANCELLATION_REASON_BLANK"
REASON_CANCELLED_FINAL = "CANCELLED_FINAL"
REASON_COMPLETED_FINAL = "COMPLETED_FINAL"
REASON_NO_CHANGE = "NO_CHANGE"
REASON_INVALID_TRANSITION = "INVALID_TRANSITION"


class FestivalTaskError(Exception):
    """Base class for festival-task service failures."""


class FestivalTaskNotFoundError(FestivalTaskError):
    """The festival task id does not exist."""


class FestivalTaskAuthorizationError(AuthorizationError, FestivalTaskError):
    """The caller may not perform this festival-task operation."""


class FestivalTaskStateError(FestivalTaskError):
    """The requested transition conflicts with the task's committed state."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class InvalidFestivalTaskError(FestivalTaskError):
    """The request names an invalid assignee, description or reason."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class FestivalTaskView:
    """One festival task with the assigner/assignee identity the UI needs."""

    id: int
    assigner_person_id: int
    assigner_name: str
    assigner_role: str
    assignee_person_id: int
    assignee_name: str
    assignee_role: str
    description: str
    status: str
    cancellation_reason: str | None
    cancelled_by_person_id: int | None
    cancelled_at: str | None
    created_at: str
    updated_at: str


def _require_roles(
    connection: sqlite3.Connection,
    actor_person_id: int,
    roles: frozenset[str],
    *,
    operation: str,
    subject_id: int | None,
) -> sqlite3.Row:
    """Authenticate the caller and require one of the current roster roles."""
    try:
        actor = require_active_actor(
            connection,
            actor_person_id,
            operation=operation,
            subject_type=SUBJECT_TYPE_FESTIVAL_TASK,
            subject_id=subject_id,
        )
    except AuthorizationError as exc:
        raise FestivalTaskAuthorizationError(exc.reason) from exc
    role = str(actor["role"]).strip().casefold()
    if role not in roles:
        reason = REASON_NOT_FC if roles == frozenset({"fc"}) else REASON_NOT_ASSIGNEE
        record_denial(
            connection,
            actor_person_id=actor_person_id,
            operation=operation,
            subject_type=SUBJECT_TYPE_FESTIVAL_TASK,
            subject_id=subject_id,
            reason=reason,
        )
        raise FestivalTaskAuthorizationError(reason)
    return actor


def _task_row(
    connection: sqlite3.Connection, task_id: int
) -> sqlite3.Row | None:
    return connection.execute(
        "SELECT * FROM task WHERE task_type = 'FESTIVAL'"
        " AND (legacy_festival_task_id = ? OR (legacy_festival_task_id IS NULL AND id = ?))",
        (task_id, task_id),
    ).fetchone()


def _assignment_rows(
    connection: sqlite3.Connection, task_id: int
) -> list[sqlite3.Row]:
    return connection.execute(
        "SELECT * FROM task_assignee WHERE task_id = ? ORDER BY id",
        (task_id,),
    ).fetchall()


def _load_view(
    connection: sqlite3.Connection, task_id: int, *, assignee_person_id: int | None = None
) -> FestivalTaskView:
    row = connection.execute(
        "SELECT COALESCE(t.legacy_festival_task_id, t.id) AS id,"
        " t.creator_id, t.description, t.cancellation,"
        " t.created_at, t.updated_at,"
        " assigner.name AS assigner_name, assigner.role AS assigner_role"
        " FROM task AS t"
        " JOIN person AS assigner ON assigner.id = t.creator_id"
        " WHERE t.id = ? AND t.task_type = 'FESTIVAL'",
        (task_id,),
    ).fetchone()
    if row is None:
        raise FestivalTaskNotFoundError(f"festival task {task_id} not found")
    assignments = _assignment_rows(connection, task_id)
    if assignee_person_id is not None:
        assignments = [row for row in assignments if int(row["person_id"]) == assignee_person_id]
    if not assignments:
        raise FestivalTaskNotFoundError(f"festival task {task_id} has no assignee")
    assignment = next(
        (
            item for item in assignments
            if int(item["cancelled"]) == 0 and item["agreement"] != "DENIED"
        ),
        assignments[-1],
    )
    assignee = connection.execute(
        "SELECT id, name, role FROM person WHERE id = ?",
        (int(assignment["person_id"]),),
    ).fetchone()
    if assignee is None:
        raise FestivalTaskNotFoundError(f"festival task {task_id} assignee is missing")
    cancel = connection.execute(
        "SELECT reason, actor_person_id, changed_at FROM task_history"
        " WHERE task_id = ? AND field_name = 'cancellation'"
        " AND new_value = 'CANCELLED' ORDER BY changed_at DESC, id DESC LIMIT 1",
        (task_id,),
    ).fetchone()
    cancelled = str(row["cancellation"]) == "CANCELLED"
    status = (
        STATUS_CANCELLED
        if cancelled
        else str(assignment["work_status"])
    )
    return FestivalTaskView(
        id=int(row["id"]),
        assigner_person_id=int(row["creator_id"]),
        assigner_name=str(row["assigner_name"]),
        assigner_role=str(row["assigner_role"]),
        assignee_person_id=int(assignee["id"]),
        assignee_name=str(assignee["name"]),
        assignee_role=str(assignee["role"]),
        description=str(row["description"]),
        status=status,
        cancellation_reason=(
            None if cancel is None or cancel["reason"] == "FESTIVAL_TASK_CANCELLED"
            else str(cancel["reason"])
        ),
        cancelled_by_person_id=(
            None
            if not cancelled or cancel is None or cancel["actor_person_id"] is None
            else int(cancel["actor_person_id"])
        ),
        cancelled_at=(
            None if not cancelled or cancel is None else str(cancel["changed_at"])
        ),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"] or row["created_at"]),
    )


def _validate_assignee(
    connection: sqlite3.Connection,
    *,
    actor_person_id: int,
    assignee_person_id: int,
) -> sqlite3.Row:
    row = connection.execute(
        "SELECT id, role, active FROM person WHERE id = ?",
        (assignee_person_id,),
    ).fetchone()
    if row is None:
        raise InvalidFestivalTaskError(REASON_ASSIGNEE_NOT_FOUND)
    if int(row["active"]) != 1:
        raise InvalidFestivalTaskError(REASON_ASSIGNEE_INACTIVE)
    if int(row["id"]) == actor_person_id:
        raise InvalidFestivalTaskError(REASON_SELF_ASSIGNMENT)
    if str(row["role"]).strip().casefold() not in _ASSIGNEE_ROLES:
        raise InvalidFestivalTaskError(REASON_INVALID_ASSIGNEE)
    return row


def _ordered_views(
    connection: sqlite3.Connection, *, where: str, parameters: tuple[object, ...],
    assignee_person_id: int | None = None,
) -> tuple[FestivalTaskView, ...]:
    rows = connection.execute(
        "SELECT DISTINCT t.id, t.created_at FROM task AS t"
        " JOIN task_assignee AS a ON a.task_id = t.id"
        " WHERE t.task_type = 'FESTIVAL' AND " + where +
        " ORDER BY t.created_at, t.id",
        parameters,
    ).fetchall()
    return tuple(
        _load_view(connection, int(row["id"]), assignee_person_id=assignee_person_id)
        for row in rows
    )


def create_festival_task(
    connection: sqlite3.Connection,
    *,
    actor_person_id: int,
    assignee_person_id: int,
    description: str,
    now: str,
) -> FestivalTaskView:
    """Create and assign one canonical festival task (FC only, Head/FCO targets)."""
    _require_roles(
        connection, actor_person_id, frozenset({"fc"}),
        operation=OPERATION_FESTIVAL_TASK_CREATE, subject_id=None,
    )
    if not description.strip():
        raise InvalidFestivalTaskError(REASON_DESCRIPTION_REQUIRED)
    _validate_assignee(
        connection, actor_person_id=actor_person_id, assignee_person_id=assignee_person_id,
    )
    result = review.create_task(
        connection, actor_person_id=actor_person_id, source_vertical_id=None,
        task_type="FESTIVAL", assignment_mode="EXPLICIT", description=description,
        assignee_person_ids=(assignee_person_id,), now=now,
    )
    return _load_view(connection, result.task_id)


def list_assigned_by(
    connection: sqlite3.Connection, *, actor_person_id: int
) -> tuple[FestivalTaskView, ...]:
    """List only the festival tasks the calling FC assigned."""
    _require_roles(
        connection,
        actor_person_id,
        frozenset({"fc"}),
        operation=OPERATION_FESTIVAL_TASK_LIST_ASSIGNED_BY,
        subject_id=None,
    )
    return _ordered_views(
        connection,
        where="t.creator_id = ?",
        parameters=(actor_person_id,),
    )


def list_assignable_people(
    connection: sqlite3.Connection, *, actor_person_id: int
) -> tuple[dict[str, object], ...]:
    """Return active Head/FCO identities for an FC assignment picker."""
    _require_roles(
        connection,
        actor_person_id,
        frozenset({"fc"}),
        operation=OPERATION_FESTIVAL_TASK_ASSIGNEES,
        subject_id=None,
    )
    rows = connection.execute(
        "SELECT id AS person_id, name, role FROM person"
        " WHERE active = 1 AND lower(trim(role)) IN ('head', 'fco')"
        " ORDER BY lower(trim(role)), lower(name), id"
    ).fetchall()
    return tuple(
        {
            "person_id": int(row["person_id"]),
            "name": str(row["name"]),
            "role": str(row["role"]),
        }
        for row in rows
    )


def list_assigned_to(
    connection: sqlite3.Connection, *, actor_person_id: int
) -> tuple[FestivalTaskView, ...]:
    """List the caller's received festival tasks, including cancelled ones."""
    _require_roles(
        connection,
        actor_person_id,
        frozenset({"head", "fco"}),
        operation=OPERATION_FESTIVAL_TASK_LIST_ASSIGNED_TO,
        subject_id=None,
    )
    return _ordered_views(
        connection,
        where="a.person_id = ?",
        parameters=(actor_person_id,),
        assignee_person_id=actor_person_id,
    )


def update_festival_task_status(
    connection: sqlite3.Connection,
    task_id: int,
    *,
    actor_person_id: int,
    status: str,
    now: str,
) -> FestivalTaskView:
    """Advance the caller's own festival task through valid work transitions."""
    _require_roles(
        connection, actor_person_id, frozenset({"head", "fco"}),
        operation=OPERATION_FESTIVAL_TASK_STATUS, subject_id=task_id,
    )
    try:
        with transaction(connection):
            task = _task_row(connection, task_id)
            if task is None:
                raise FestivalTaskNotFoundError(f"festival task {task_id} not found")
            canonical_id = int(task["id"])
            assignment = next((
                row for row in reversed(_assignment_rows(connection, canonical_id))
                if int(row["person_id"]) == actor_person_id
            ), None)
            if assignment is None:
                raise FestivalTaskAuthorizationError(REASON_NOT_ASSIGNEE)
            if task["cancellation"] == "CANCELLED":
                raise FestivalTaskStateError(REASON_CANCELLED_FINAL)
            if assignment["cancelled"]:
                raise FestivalTaskAuthorizationError(REASON_NOT_ASSIGNEE)
            if assignment["agreement"] == "AWAITING" and status == STATUS_IN_PROGRESS:
                # The legacy Start action explicitly accepted and started the assignment.
                tasks.set_agreement(
                    connection, canonical_id, actor_person_id, actor_person_id, "ACCEPTED", now=now
                )
            tasks.update_work_status(connection, canonical_id, actor_person_id, status, now=now)
            return _load_view(connection, canonical_id, assignee_person_id=actor_person_id)
    except tasks.TaskStateError as error:
        raise FestivalTaskStateError(error.code) from error
    except FestivalTaskAuthorizationError:
        record_denial(
            connection, actor_person_id=actor_person_id,
            operation=OPERATION_FESTIVAL_TASK_STATUS, subject_type=SUBJECT_TYPE_FESTIVAL_TASK,
            subject_id=task_id, reason=REASON_NOT_ASSIGNEE,
        )
        raise


def cancel_festival_task(
    connection: sqlite3.Connection,
    task_id: int,
    *,
    actor_person_id: int,
    reason: str | None,
    now: str,
) -> FestivalTaskView:
    """Cancel the caller's own unfinished task; cancellation is terminal."""
    _require_roles(
        connection, actor_person_id, frozenset({"fc"}),
        operation=OPERATION_FESTIVAL_TASK_CANCEL, subject_id=task_id,
    )
    try:
        with transaction(connection):
            task = _task_row(connection, task_id)
            if task is None:
                raise FestivalTaskNotFoundError(f"festival task {task_id} not found")
            canonical_id = int(task["id"])
            if int(task["creator_id"]) != actor_person_id:
                raise FestivalTaskAuthorizationError(REASON_NOT_ASSIGNER)
            if task["cancellation"] == "CANCELLED":
                raise FestivalTaskStateError(REASON_CANCELLED_FINAL)
            if reason is not None and not reason.strip():
                raise InvalidFestivalTaskError(REASON_REASON_BLANK)
            tasks.cancel_task(
                connection, canonical_id, actor_person_id, reason or "FESTIVAL_TASK_CANCELLED",
                now=now,
            )
            return _load_view(connection, canonical_id)
    except tasks.TaskStateError as error:
        raise FestivalTaskStateError(error.code) from error
    except FestivalTaskAuthorizationError:
        record_denial(
            connection, actor_person_id=actor_person_id,
            operation=OPERATION_FESTIVAL_TASK_CANCEL, subject_type=SUBJECT_TYPE_FESTIVAL_TASK,
            subject_id=task_id, reason=REASON_NOT_ASSIGNER,
        )
        raise


__all__ = [
    "FestivalTaskAuthorizationError",
    "FestivalTaskError",
    "FestivalTaskNotFoundError",
    "FestivalTaskStateError",
    "FestivalTaskView",
    "InvalidFestivalTaskError",
    "STATUS_CANCELLED",
    "STATUS_COMPLETED",
    "STATUS_IN_PROGRESS",
    "STATUS_NOT_STARTED",
    "cancel_festival_task",
    "create_festival_task",
    "list_assigned_by",
    "list_assigned_to",
    "list_assignable_people",
    "update_festival_task_status",
]
