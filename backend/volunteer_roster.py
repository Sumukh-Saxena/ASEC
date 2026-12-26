"""Dynamic volunteer roster management (Slice 3; OD-F-3, FR-ROS-04/05).

* Only active AHs may add volunteers (name + roll number only, phone NULL)
  into their own vertical with themselves as ``person_vertical.reports_to``.
* Matching an existing volunteer by roll number (case-insensitive) attaches
  them to the vertical keeping saved details, returns the saved name, and
  notifies their earliest-attached AH (earliest ``person_vertical.created_at``).
* Matching a non-volunteer role is rejected.
* Removing a volunteer from a vertical unassigns their unfinished tasks in that
  vertical, notifies each task's creator, and leaves empty tasks ACTIVE (never
  marked completed). If no vertical remains, sets ``active = 0`` and revokes
  all active sessions immediately. People are never hard-deleted.
* Any pending leave request for that vertical is closed (hooked by Slice 4).
* Admin removal is backend/CLI only (no Admin UI route).
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from backend import auth, tasks
from backend.authorization import record_denial
from backend.db.connection import transaction
from backend.roster import is_valid_roll_number

REASON_NOT_AH = "NOT_AH"
REASON_NOT_IN_VERTICAL = "NOT_IN_VERTICAL"
REASON_NOT_VOLUNTEER = "NOT_VOLUNTEER"
REASON_NOT_OWNER = "NOT_OWNER"
REASON_NOT_FOUND = "NOT_FOUND"
REASON_INVALID_INPUT = "INVALID_INPUT"
REASON_PHONE_CONFLICT = "PHONE_CONFLICT"
REASON_ALREADY_IN_VERTICAL = "ALREADY_IN_VERTICAL"


class VolunteerRosterError(Exception):
    """Base error for volunteer roster mutations."""

    def __init__(self, reason: str, message: str | None = None) -> None:
        self.reason = reason
        self.message = message or reason
        super().__init__(self.message)


class VolunteerRosterAuthorizationError(VolunteerRosterError):
    pass


class VolunteerRosterConflictError(VolunteerRosterError):
    pass


class VolunteerRosterNotFoundError(VolunteerRosterError):
    pass


class VolunteerRosterValidationError(VolunteerRosterError):
    pass


@dataclass(frozen=True)
class AddVolunteerResult:
    person_id: int
    name: str
    roll_number: str
    vertical_id: int
    attached_existing: bool
    reactivated: bool
    notified_earliest_ah_id: int | None
    google_display_name: str | None


@dataclass(frozen=True)
class RemoveVolunteerResult:
    person_id: int
    vertical_id: int
    unassigned_task_ids: tuple[int, ...]
    notified_creator_ids: tuple[int, ...]
    deactivated: bool
    sessions_revoked: int
    closed_leave_request_ids: tuple[int, ...]


def _insert_notification(
    connection: sqlite3.Connection,
    *,
    recipient_person_id: int,
    event_type: str,
    now: str,
    dedupe_key: str,
    task_id: int | None = None,
    subject_person_id: int | None = None,
) -> None:
    connection.execute(
        "INSERT OR IGNORE INTO notification"
        " (event_type, recipient_person_id, dedupe_key, task_id,"
        "  subject_person_id, delivery_state, created_at)"
        " VALUES (?, ?, ?, ?, ?, 'PENDING', ?)",
        (
            event_type,
            recipient_person_id,
            dedupe_key,
            task_id,
            subject_person_id,
            now,
        ),
    )


def _close_pending_leave_requests(
    connection: sqlite3.Connection,
    *,
    person_id: int,
    vertical_id: int,
    decided_by: int,
    now: str,
    reason: str = "Membership removed",
) -> tuple[int, ...]:
    """Close any pending leave request for (person_id, vertical_id) if table exists."""
    table_exists = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='vertical_leave_request'"
    ).fetchone()
    if table_exists is None:
        return ()
    rows = connection.execute(
        "SELECT id FROM vertical_leave_request"
        " WHERE person_id = ? AND vertical_id = ? AND status = 'PENDING'",
        (person_id, vertical_id),
    ).fetchall()
    if not rows:
        return ()
    ids = tuple(int(r["id"]) for r in rows)
    connection.execute(
        "UPDATE vertical_leave_request"
        " SET status = 'CLOSED', decided_by = ?, decided_at = ?, decision_note = ?"
        " WHERE person_id = ? AND vertical_id = ? AND status = 'PENDING'",
        (decided_by, now, reason, person_id, vertical_id),
    )
    return ids


def add_volunteer(
    connection: sqlite3.Connection,
    *,
    actor_person_id: int,
    vertical_id: int,
    name: str,
    roll_number: str,
    now: str,
) -> AddVolunteerResult:
    """AH adds a new or existing volunteer into their own vertical."""
    clean_name = name.strip()
    clean_roll = roll_number.strip().lower()
    if clean_name == "" or clean_roll == "":
        raise VolunteerRosterValidationError(
            REASON_INVALID_INPUT, "Name and roll number are required."
        )
    if not is_valid_roll_number(clean_roll):
        raise VolunteerRosterValidationError(
            REASON_INVALID_INPUT, "Roll number must not contain spaces or '@'."
        )

    with transaction(connection):
        actor = connection.execute(
            "SELECT id, role, active FROM person WHERE id = ?",
            (actor_person_id,),
        ).fetchone()
        if (
            actor is None
            or int(actor["active"]) != 1
            or str(actor["role"]).strip() != "AH"
        ):
            record_denial(
                connection,
                actor_person_id=actor_person_id,
                operation="VOLUNTEER_ADD",
                subject_type="PERSON",
                subject_id=None,
                reason=REASON_NOT_AH,
            )
            raise VolunteerRosterAuthorizationError(REASON_NOT_AH)

        in_vertical = connection.execute(
            "SELECT 1 FROM person_vertical WHERE person_id = ? AND vertical_id = ?",
            (actor_person_id, vertical_id),
        ).fetchone()
        if in_vertical is None:
            record_denial(
                connection,
                actor_person_id=actor_person_id,
                operation="VOLUNTEER_ADD",
                subject_type="VERTICAL",
                subject_id=vertical_id,
                reason=REASON_NOT_IN_VERTICAL,
            )
            raise VolunteerRosterAuthorizationError(REASON_NOT_IN_VERTICAL)

        existing = connection.execute(
            "SELECT id, name, roll_number, role, active, phone, google_display_name"
            " FROM person WHERE roll_number = ? COLLATE NOCASE",
            (clean_roll,),
        ).fetchone()

        if existing is not None:
            if str(existing["role"]).strip() != "Volunteer":
                raise VolunteerRosterConflictError(
                    REASON_NOT_VOLUNTEER,
                    "That roll number belongs to a non-volunteer account.",
                )
            person_id = int(existing["id"])
            saved_name = str(existing["name"])
            saved_roll = str(existing["roll_number"])
            google_name = (
                None
                if existing["google_display_name"] is None
                else str(existing["google_display_name"])
            )
            was_inactive = int(existing["active"]) == 0

            already_member = connection.execute(
                "SELECT 1 FROM person_vertical WHERE person_id = ? AND vertical_id = ?",
                (person_id, vertical_id),
            ).fetchone()
            if already_member is not None and not was_inactive:
                raise VolunteerRosterConflictError(
                    REASON_ALREADY_IN_VERTICAL,
                    "This volunteer is already in this vertical.",
                )

            if was_inactive:
                phone = existing["phone"]
                clear_phone = False
                if phone is not None:
                    collision = connection.execute(
                        "SELECT id FROM person"
                        " WHERE active = 1 AND phone = ? AND id != ?",
                        (str(phone), person_id),
                    ).fetchone()
                    if collision is not None:
                        clear_phone = True
                if clear_phone:
                    connection.execute(
                        "UPDATE person SET active = 1, phone = NULL WHERE id = ?",
                        (person_id,),
                    )
                else:
                    connection.execute(
                        "UPDATE person SET active = 1 WHERE id = ?",
                        (person_id,),
                    )

            # Find earliest-attached AH before adding this new edge.
            earliest = connection.execute(
                "SELECT reports_to FROM person_vertical"
                " WHERE person_id = ? AND reports_to IS NOT NULL"
                " ORDER BY created_at ASC, vertical_id ASC LIMIT 1",
                (person_id,),
            ).fetchone()
            notified_ah_id: int | None = None
            if earliest is not None and earliest["reports_to"] is not None:
                candidate = int(earliest["reports_to"])
                if candidate != actor_person_id:
                    notified_ah_id = candidate

            if already_member is None:
                connection.execute(
                    "INSERT INTO person_vertical"
                    " (person_id, vertical_id, reports_to, created_at)"
                    " VALUES (?, ?, ?, ?)",
                    (person_id, vertical_id, actor_person_id, now),
                )

            if notified_ah_id is not None:
                _insert_notification(
                    connection,
                    recipient_person_id=notified_ah_id,
                    event_type="VOLUNTEER_SHARED_VERTICAL",
                    subject_person_id=person_id,
                    now=now,
                    dedupe_key=f"vol-shared:{person_id}:{vertical_id}:{notified_ah_id}",
                )

            return AddVolunteerResult(
                person_id=person_id,
                name=saved_name,
                roll_number=saved_roll,
                vertical_id=vertical_id,
                attached_existing=True,
                reactivated=was_inactive,
                notified_earliest_ah_id=notified_ah_id,
                google_display_name=google_name,
            )

        cursor = connection.execute(
            "INSERT INTO person (name, phone, role, active, roll_number)"
            " VALUES (?, NULL, 'Volunteer', 1, ?)",
            (clean_name, clean_roll),
        )
        new_person_id = int(cursor.lastrowid)  # type: ignore[arg-type]
        connection.execute(
            "INSERT INTO person_vertical"
            " (person_id, vertical_id, reports_to, created_at)"
            " VALUES (?, ?, ?, ?)",
            (new_person_id, vertical_id, actor_person_id, now),
        )
        return AddVolunteerResult(
            person_id=new_person_id,
            name=clean_name,
            roll_number=clean_roll,
            vertical_id=vertical_id,
            attached_existing=False,
            reactivated=False,
            notified_earliest_ah_id=None,
            google_display_name=None,
        )


def remove_volunteer_from_vertical(
    connection: sqlite3.Connection,
    *,
    actor_person_id: int,
    person_id: int,
    vertical_id: int,
    now: str,
    allow_admin: bool = False,
) -> RemoveVolunteerResult:
    """Remove a volunteer from one vertical without hard-deleting them."""
    with transaction(connection):
        actor = connection.execute(
            "SELECT id, role, active FROM person WHERE id = ?",
            (actor_person_id,),
        ).fetchone()
        if actor is None or int(actor["active"]) != 1:
            raise VolunteerRosterAuthorizationError(REASON_NOT_AH)
        actor_role = str(actor["role"]).strip()

        if actor_role == "Admin":
            if not allow_admin:
                raise VolunteerRosterAuthorizationError(REASON_NOT_OWNER)
        elif actor_role != "AH":
            raise VolunteerRosterAuthorizationError(REASON_NOT_AH)

        target = connection.execute(
            "SELECT id, name, role, active FROM person WHERE id = ?",
            (person_id,),
        ).fetchone()
        if target is None:
            raise VolunteerRosterNotFoundError(REASON_NOT_FOUND)
        if str(target["role"]).strip() != "Volunteer":
            raise VolunteerRosterConflictError(
                REASON_NOT_VOLUNTEER, "Only volunteers can be removed this way."
            )

        edge = connection.execute(
            "SELECT reports_to FROM person_vertical"
            " WHERE person_id = ? AND vertical_id = ?",
            (person_id, vertical_id),
        ).fetchone()
        if edge is None:
            raise VolunteerRosterNotFoundError(REASON_NOT_FOUND)

        if actor_role == "AH" and (
            edge["reports_to"] is None or int(edge["reports_to"]) != actor_person_id
        ):
            record_denial(
                connection,
                actor_person_id=actor_person_id,
                operation="VOLUNTEER_REMOVE",
                subject_type="PERSON",
                subject_id=person_id,
                reason=REASON_NOT_OWNER,
            )
            raise VolunteerRosterAuthorizationError(REASON_NOT_OWNER)

        # Unassign unfinished tasks in this vertical; leave tasks ACTIVE.
        unfinished = connection.execute(
            "SELECT a.id AS assignee_id, a.task_id, t.creator_id, t.description"
            " FROM task_assignee AS a"
            " JOIN task AS t ON t.id = a.task_id"
            " WHERE a.person_id = ? AND a.cancelled = 0"
            " AND a.work_status != 'COMPLETED' AND a.agreement != 'DENIED'"
            " AND t.cancellation = 'ACTIVE'"
            " AND COALESCE(t.responsible_vertical_id, t.source_vertical_id) = ?",
            (person_id, vertical_id),
        ).fetchall()

        unassigned_task_ids = list(tasks.cancel_removed_volunteer_delegations(
            connection, person_id=person_id, vertical_id=vertical_id,
            actor_person_id=actor_person_id, now=now,
        ))
        notified_creators: list[int] = []
        for row in unfinished:
            assignee_id = int(row["assignee_id"])
            task_id = int(row["task_id"])
            creator_id = int(row["creator_id"])
            connection.execute(
                "UPDATE task_assignee SET cancelled = 1 WHERE id = ?",
                (assignee_id,),
            )
            connection.execute(
                "INSERT INTO task_history"
                " (task_id, field_name, old_value, new_value, actor_person_id,"
                "  actor_role, actor_vertical_id, reason, changed_at)"
                " VALUES (?, 'assignee_removed', ?, NULL, ?, ?, ?, ?, ?)",
                (
                    task_id,
                    str(person_id),
                    actor_person_id,
                    actor_role,
                    vertical_id,
                    "volunteer removed from vertical",
                    now,
                ),
            )
            unassigned_task_ids.append(task_id)
            _insert_notification(
                connection,
                recipient_person_id=creator_id,
                event_type="ASSIGNEE_REMOVED_FROM_VERTICAL",
                task_id=task_id,
                now=now,
                dedupe_key=f"vol-rm:{task_id}:{person_id}:{now}",
            )
            if creator_id not in notified_creators:
                notified_creators.append(creator_id)

        closed_ids = _close_pending_leave_requests(
            connection,
            person_id=person_id,
            vertical_id=vertical_id,
            decided_by=actor_person_id,
            now=now,
        )

        connection.execute(
            "DELETE FROM person_vertical WHERE person_id = ? AND vertical_id = ?",
            (person_id, vertical_id),
        )

        remaining = connection.execute(
            "SELECT COUNT(*) FROM person_vertical WHERE person_id = ?",
            (person_id,),
        ).fetchone()
        deactivated = False
        sessions_revoked = 0
        if remaining is None or int(remaining[0]) == 0:
            connection.execute(
                "UPDATE person SET active = 0 WHERE id = ?",
                (person_id,),
            )
            sessions_revoked = auth.revoke_all_sessions(
                connection, person_id, now=now
            )
            deactivated = True

        return RemoveVolunteerResult(
            person_id=person_id,
            vertical_id=vertical_id,
            unassigned_task_ids=tuple(unassigned_task_ids),
            notified_creator_ids=tuple(notified_creators),
            deactivated=deactivated,
            sessions_revoked=sessions_revoked,
            closed_leave_request_ids=closed_ids,
        )
