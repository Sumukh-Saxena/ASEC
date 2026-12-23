"""Festival-level task assignment by an FC (S2c).

Feature scope: SPEC §§4.1 item 6, 4.5, 4.6, 5.8; SRS FR-AUT-01/02/04/06,
FR-TSK-11, FR-NOT-01/04/05.

These tasks are deliberately independent of the vertical ``task`` /
``task_assignee`` workflow: they carry no vertical id, no proposal and no
approval state, and they never create or change a vertical task. Only an active
FC may assign, and only to one active Head or active FCO. The assignee may
advance their own task; the assigning FC may cancel their own unfinished task.
Every change is appended to ``festival_task_history`` and staged through the
shared notification pipeline.

Each mutation runs in one ``BEGIN IMMEDIATE`` transaction: the current status is
read and the write is conditional inside the same transaction, so a status
completion racing an FC cancellation has exactly one winner and the loser sees
the committed state and is refused.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from backend.authorization import (
    AuthorizationError,
    record_denial,
    require_active_actor,
)
from backend.db.connection import transaction
from backend.notification_events import (
    EVENT_FESTIVAL_TASK_ASSIGNED,
    EVENT_FESTIVAL_TASK_STATUS_CHANGED,
    festival_task_event_key,
    stage_notification,
)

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
_VALID_TRANSITIONS = frozenset(
    {
        (STATUS_NOT_STARTED, STATUS_IN_PROGRESS),
        (STATUS_IN_PROGRESS, STATUS_COMPLETED),
    }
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
        "SELECT * FROM festival_task WHERE id = ?", (task_id,)
    ).fetchone()


def _load_view(connection: sqlite3.Connection, task_id: int) -> FestivalTaskView:
    row = connection.execute(
        "SELECT t.id, t.assigner_person_id, t.assignee_person_id,"
        " t.description, t.status, t.cancellation_reason,"
        " t.cancelled_by_person_id, t.cancelled_at, t.created_at, t.updated_at,"
        " assigner.name AS assigner_name, assigner.role AS assigner_role,"
        " assignee.name AS assignee_name, assignee.role AS assignee_role"
        " FROM festival_task AS t"
        " JOIN person AS assigner ON assigner.id = t.assigner_person_id"
        " JOIN person AS assignee ON assignee.id = t.assignee_person_id"
        " WHERE t.id = ?",
        (task_id,),
    ).fetchone()
    if row is None:
        raise FestivalTaskNotFoundError(f"festival task {task_id} not found")
    return FestivalTaskView(
        id=int(row["id"]),
        assigner_person_id=int(row["assigner_person_id"]),
        assigner_name=str(row["assigner_name"]),
        assigner_role=str(row["assigner_role"]),
        assignee_person_id=int(row["assignee_person_id"]),
        assignee_name=str(row["assignee_name"]),
        assignee_role=str(row["assignee_role"]),
        description=str(row["description"]),
        status=str(row["status"]),
        cancellation_reason=row["cancellation_reason"],
        cancelled_by_person_id=(
            None
            if row["cancelled_by_person_id"] is None
            else int(row["cancelled_by_person_id"])
        ),
        cancelled_at=row["cancelled_at"],
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


def _append_history(
    connection: sqlite3.Connection,
    *,
    task_id: int,
    old_value: str | None,
    new_value: str,
    reason: str | None,
    actor: sqlite3.Row,
    changed_at: str,
) -> int:
    """Append one append-only status history row and return its id."""
    cursor = connection.execute(
        "INSERT INTO festival_task_history (festival_task_id, field_name,"
        " old_value, new_value, reason, changed_at, actor_person_id,"
        " actor_role, actor_vertical_id)"
        " VALUES (?, 'status', ?, ?, ?, ?, ?, ?, NULL)",
        (
            task_id,
            old_value,
            new_value,
            reason,
            changed_at,
            int(actor["id"]),
            str(actor["role"]),
        ),
    )
    return int(cursor.lastrowid or 0)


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
    connection: sqlite3.Connection, *, where: str, parameters: tuple[object, ...]
) -> tuple[FestivalTaskView, ...]:
    rows = connection.execute(
        "SELECT t.id FROM festival_task AS t"
        f" WHERE {where} ORDER BY t.created_at, t.id",
        parameters,
    ).fetchall()
    return tuple(_load_view(connection, int(row["id"])) for row in rows)


def create_festival_task(
    connection: sqlite3.Connection,
    *,
    actor_person_id: int,
    assignee_person_id: int,
    description: str,
    now: str,
) -> FestivalTaskView:
    """Create and assign one festival task (FC only, Head/FCO targets only)."""
    actor = _require_roles(
        connection,
        actor_person_id,
        frozenset({"fc"}),
        operation=OPERATION_FESTIVAL_TASK_CREATE,
        subject_id=None,
    )
    text = description.strip()
    if not text:
        raise InvalidFestivalTaskError(REASON_DESCRIPTION_REQUIRED)
    _validate_assignee(
        connection,
        actor_person_id=actor_person_id,
        assignee_person_id=assignee_person_id,
    )
    with transaction(connection):
        cursor = connection.execute(
            "INSERT INTO festival_task (assigner_person_id, assignee_person_id,"
            " description, status, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (
                actor_person_id,
                assignee_person_id,
                text,
                STATUS_NOT_STARTED,
                now,
                now,
            ),
        )
        task_id = int(cursor.lastrowid or 0)
        history_id = _append_history(
            connection,
            task_id=task_id,
            old_value=None,
            new_value=STATUS_NOT_STARTED,
            reason=None,
            actor=actor,
            changed_at=now,
        )
        stage_notification(
            connection,
            event_type=EVENT_FESTIVAL_TASK_ASSIGNED,
            recipient_person_id=assignee_person_id,
            dedupe_key=festival_task_event_key(
                EVENT_FESTIVAL_TASK_ASSIGNED, task_id, assignee_person_id, history_id
            ),
            created_at=now,
            festival_task_id=task_id,
            festival_task_history_id=history_id,
        )
        return _load_view(connection, task_id)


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
        where="t.assigner_person_id = ?",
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
        {"person_id": int(row["person_id"]), "name": str(row["name"]), "role": str(row["role"])}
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
        where="t.assignee_person_id = ?",
        parameters=(actor_person_id,),
    )


def update_festival_task_status(
    connection: sqlite3.Connection,
    task_id: int,
    *,
    actor_person_id: int,
    status: str,
    now: str,
) -> FestivalTaskView:
    """Advance the caller's own task through the valid work-status transitions."""
    actor = _require_roles(
        connection,
        actor_person_id,
        frozenset({"head", "fco"}),
        operation=OPERATION_FESTIVAL_TASK_STATUS,
        subject_id=task_id,
    )
    # Ownership is immutable, so check it before the transaction: a refusal
    # must be recorded outside the rejected operation's rollback (FR-AUT-06).
    owner = _task_row(connection, task_id)
    if owner is not None and int(owner["assignee_person_id"]) != actor_person_id:
        record_denial(
            connection,
            actor_person_id=actor_person_id,
            operation=OPERATION_FESTIVAL_TASK_STATUS,
            subject_type=SUBJECT_TYPE_FESTIVAL_TASK,
            subject_id=task_id,
            reason=REASON_NOT_ASSIGNEE,
        )
        raise FestivalTaskAuthorizationError(REASON_NOT_ASSIGNEE)
    with transaction(connection):
        row = _task_row(connection, task_id)
        if row is None:
            raise FestivalTaskNotFoundError(f"festival task {task_id} not found")
        if int(row["assignee_person_id"]) != actor_person_id:
            raise FestivalTaskAuthorizationError(REASON_NOT_ASSIGNEE)
        current = str(row["status"])
        if current == STATUS_CANCELLED:
            raise FestivalTaskStateError(REASON_CANCELLED_FINAL)
        if current == STATUS_COMPLETED:
            raise FestivalTaskStateError(REASON_COMPLETED_FINAL)
        if status == current:
            raise FestivalTaskStateError(REASON_NO_CHANGE)
        if (current, status) not in _VALID_TRANSITIONS:
            raise FestivalTaskStateError(REASON_INVALID_TRANSITION)
        cursor = connection.execute(
            "UPDATE festival_task SET status = ?, updated_at = ? "
            "WHERE id = ? AND status = ?",
            (status, now, task_id, current),
        )
        if cursor.rowcount == 0:
            # Another transaction committed first; recheck current state.
            fresh = _task_row(connection, task_id)
            current = str(fresh["status"]) if fresh is not None else current
            if current == STATUS_CANCELLED:
                raise FestivalTaskStateError(REASON_CANCELLED_FINAL)
            if current == STATUS_COMPLETED:
                raise FestivalTaskStateError(REASON_COMPLETED_FINAL)
            raise FestivalTaskStateError(REASON_NO_CHANGE)
        history_id = _append_history(
            connection,
            task_id=task_id,
            old_value=current,
            new_value=status,
            reason=None,
            actor=actor,
            changed_at=now,
        )
        stage_notification(
            connection,
            event_type=EVENT_FESTIVAL_TASK_STATUS_CHANGED,
            recipient_person_id=int(row["assigner_person_id"]),
            dedupe_key=festival_task_event_key(
                EVENT_FESTIVAL_TASK_STATUS_CHANGED,
                task_id,
                int(row["assigner_person_id"]),
                history_id,
            ),
            created_at=now,
            festival_task_id=task_id,
            festival_task_history_id=history_id,
        )
        return _load_view(connection, task_id)


def cancel_festival_task(
    connection: sqlite3.Connection,
    task_id: int,
    *,
    actor_person_id: int,
    reason: str | None,
    now: str,
) -> FestivalTaskView:
    """Cancel the caller's own unfinished task; cancellation is terminal."""
    actor = _require_roles(
        connection,
        actor_person_id,
        frozenset({"fc"}),
        operation=OPERATION_FESTIVAL_TASK_CANCEL,
        subject_id=task_id,
    )
    # Ownership is immutable; record a refusal before the transaction rolls
    # back (FR-AUT-06).
    owner = _task_row(connection, task_id)
    if owner is not None and int(owner["assigner_person_id"]) != actor_person_id:
        record_denial(
            connection,
            actor_person_id=actor_person_id,
            operation=OPERATION_FESTIVAL_TASK_CANCEL,
            subject_type=SUBJECT_TYPE_FESTIVAL_TASK,
            subject_id=task_id,
            reason=REASON_NOT_ASSIGNER,
        )
        raise FestivalTaskAuthorizationError(REASON_NOT_ASSIGNER)
    reason_text: str | None = None
    if reason is not None:
        reason_text = reason.strip()
        if not reason_text:
            raise InvalidFestivalTaskError(REASON_REASON_BLANK)
    with transaction(connection):
        row = _task_row(connection, task_id)
        if row is None:
            raise FestivalTaskNotFoundError(f"festival task {task_id} not found")
        if int(row["assigner_person_id"]) != actor_person_id:
            raise FestivalTaskAuthorizationError(REASON_NOT_ASSIGNER)
        current = str(row["status"])
        if current == STATUS_COMPLETED:
            raise FestivalTaskStateError(REASON_COMPLETED_FINAL)
        if current == STATUS_CANCELLED:
            raise FestivalTaskStateError(REASON_CANCELLED_FINAL)
        cursor = connection.execute(
            "UPDATE festival_task SET status = ?, cancellation_reason = ?,"
            " cancelled_by_person_id = ?, cancelled_at = ?, updated_at = ?"
            " WHERE id = ? AND status NOT IN (?, ?)",
            (STATUS_CANCELLED, reason_text, actor_person_id, now, now, task_id,
             STATUS_COMPLETED, STATUS_CANCELLED),
        )
        if cursor.rowcount == 0:
            fresh = _task_row(connection, task_id)
            current = str(fresh["status"]) if fresh is not None else current
            if current == STATUS_COMPLETED:
                raise FestivalTaskStateError(REASON_COMPLETED_FINAL)
            if current == STATUS_CANCELLED:
                raise FestivalTaskStateError(REASON_CANCELLED_FINAL)
            raise FestivalTaskStateError(REASON_NO_CHANGE)
        history_id = _append_history(
            connection,
            task_id=task_id,
            old_value=current,
            new_value=STATUS_CANCELLED,
            reason=reason_text,
            actor=actor,
            changed_at=now,
        )
        stage_notification(
            connection,
            event_type=EVENT_FESTIVAL_TASK_STATUS_CHANGED,
            recipient_person_id=int(row["assignee_person_id"]),
            dedupe_key=festival_task_event_key(
                EVENT_FESTIVAL_TASK_STATUS_CHANGED,
                task_id,
                int(row["assignee_person_id"]),
                history_id,
            ),
            created_at=now,
            festival_task_id=task_id,
            festival_task_history_id=history_id,
        )
        return _load_view(connection, task_id)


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
    "update_festival_task_status",
]
