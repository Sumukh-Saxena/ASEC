"""Response payloads as explicit allow-lists (W2/W3; plan §4.2, NFR-SEC-03).

A serializer is the only place a field leaves the backend. It takes the
authenticated person the database returned, never a request value, and it never
includes a token except in the one verify response that issues it.

W3 adds the task and proposal-review payloads. Message content appears in
exactly one serializer (:func:`proposal_review_payload`), which is the Phase 6
reviewer view NFR-SEC-03 exception (b) allows; every other payload is built
from columns, never from source text. A person's phone number appears only in
the payloads whose caller passes :func:`backend.visibility.visible_fields` for
that person (including ``GET /me`` for the caller's own record) and is absent,
never ``null``, otherwise.
"""

from __future__ import annotations

from datetime import UTC, datetime

from backend.approvals import ApprovalView, DecisionResult
from backend.auth import AuthenticatedPerson, Session
from backend.coordination import (
    CoordinationTaskDetail,
    CoordinationTracking,
    DecidedRequestView,
    NudgeResult,
    OutstandingTaskView,
    PendingRequestView,
)
from backend.dashboards import (
    AdminDashboard,
    AHDashboard,
    AssigneeView,
    BacklogSummary,
    FestivalHeadsDirectory,
    FestivalOverview,
    HeadDashboard,
    ReviewQueueItem,
    TaskProgressView,
    VisiblePerson,
    VolunteerDashboard,
)
from backend.festival_announcements import FestivalAnnouncementView
from backend.festival_escalations import EscalationSummary
from backend.festival_tasks import FestivalTaskView
from backend.masking import mask_pii
from backend.notification_delivery import NotificationView
from backend.review import (
    AcceptResult,
    EditResult,
    EffectiveAssignee,
    EffectiveDraft,
    EvalProposal,
    FieldProvenance,
    ProposalReviewView,
    RejectResult,
    ReviewMessage,
)
from backend.system_control import SystemState
from backend.tasks import (
    DelegationSummary,
    MyAssignment,
    TaskHistoryEntry,
    TaskSummary,
)
from backend.team import PersonTasks, TeamView
from backend.visibility import PersonRecord


def person_payload(person: AuthenticatedPerson) -> dict[str, object]:
    """The caller's own identity: id, current role and current verticals."""
    return {
        "id": person.person_id,
        "role": person.role,
        "vertical_ids": list(person.vertical_ids),
    }


def session_payload(
    session: Session, person: AuthenticatedPerson
) -> dict[str, object]:
    """The one response that carries the plaintext token (returned once)."""
    return {
        "token": session.token,
        "expires_at": session.expires_at,
        "person": person_payload(person),
    }


def _my_assignment_payload(assignment: MyAssignment) -> dict[str, object]:
    """The caller's own assignment row; the assigner appears only when known."""
    payload: dict[str, object] = {
        "agreement": assignment.agreement,
        "work_status": assignment.work_status,
    }
    if assignment.assigned_by is not None:
        payload["assigned_by"] = {
            "person_id": assignment.assigned_by.person_id,
            "name": assignment.assigned_by.name,
            "role": assignment.assigned_by.role,
        }
    return payload


def _escalation_summary_payload(
    escalation: EscalationSummary | None,
) -> dict[str, object] | None:
    if escalation is None:
        return None
    return {
        "id": escalation.id,
        "title": escalation.title,
        "description": escalation.description,
        "status": escalation.status,
        "raised_at": escalation.raised_at,
        "updated_at": escalation.updated_at,
    }


def task_payload(task: TaskSummary) -> dict[str, object]:
    """One read-model row (plan §4.5). No content, no roster personal data."""
    return {
        "id": task.id,
        "proposal_id": task.proposal_id,
        "origin": task.origin,
        "task_type": task.task_type,
        "source_vertical_id": task.source_vertical_id,
        "responsible_vertical_id": task.responsible_vertical_id,
        "creator_id": task.creator_id,
        "creator_role": task.creator_role,
        "description": task.description,
        "assignment_mode": task.assignment_mode,
        "people_needed": task.people_needed,
        "people_needed_unlimited": task.people_needed_unlimited,
        "cancellation": task.cancellation,
        "version": task.version,
        "accepted_count": task.accepted_count,
        "completed_count": task.completed_count,
        "my_assignment": (
            None
            if task.my_assignment is None
            else _my_assignment_payload(task.my_assignment)
        ),
        "escalation": _escalation_summary_payload(task.escalation),
        "approval_state": task.approval_state,
        "approval_request_id": task.approval_request_id,
        "declined": task.declined,
        "updated_at": task.updated_at,
    }


def delegation_payload(delegation: DelegationSummary) -> dict[str, object]:
    """One delegation row: lineage, participants, status and context."""
    return {
        "id": delegation.id,
        "task_id": delegation.task_id,
        "parent_delegation_id": delegation.parent_delegation_id,
        "root_assignment_id": delegation.root_assignment_id,
        "original_creator_id": delegation.original_creator_id,
        "original_assignee_id": delegation.original_assignee_id,
        "delegated_by_person_id": delegation.delegated_by_person_id,
        "delegated_by_name": delegation.delegated_by_name,
        "delegated_by_role": delegation.delegated_by_role,
        "delegated_to_person_id": delegation.delegated_to_person_id,
        "delegated_to_name": delegation.delegated_to_name,
        "delegated_to_role": delegation.delegated_to_role,
        "vertical_id": delegation.vertical_id,
        "agreement": delegation.agreement,
        "agreed_at": delegation.agreed_at,
        "work_status": delegation.work_status,
        "cancelled": delegation.cancelled,
        "created_at": delegation.created_at,
        "updated_at": delegation.updated_at,
        "client_request_id": delegation.client_request_id,
        "reassigned_from_delegation_id": delegation.reassigned_from_delegation_id,
        "active_child_count": delegation.active_child_count,
    }


def delegations_payload(
    delegations: tuple[DelegationSummary, ...],
) -> list[dict[str, object]]:
    """Allow-list projection of a delegation collection."""
    return [delegation_payload(item) for item in delegations]


def task_history_payload(
    entries: tuple[TaskHistoryEntry, ...],
) -> list[dict[str, object]]:
    """Append-only task history rows in recorded order."""
    return [
        {
            "id": entry.id,
            "task_id": entry.task_id,
            "field_name": entry.field_name,
            "old_value": entry.old_value,
            "new_value": entry.new_value,
            "changed_at": entry.changed_at,
            "actor_person_id": entry.actor_person_id,
            "actor_role": entry.actor_role,
            "actor_vertical_id": entry.actor_vertical_id,
            "reason": entry.reason,
        }
        for entry in entries
    ]


def _assignee_payload(assignee: EffectiveAssignee) -> dict[str, object]:
    return {
        "text": assignee.assignee_text,
        "resolution": assignee.resolution,
        "person_id": assignee.person_id,
        "resolved_via": assignee.resolved_via,
    }


def _draft_payload(draft: EffectiveDraft) -> dict[str, object]:
    return {
        "description": draft.description,
        "assignment_mode": draft.assignment_mode,
        "assignees": [_assignee_payload(item) for item in draft.assignees],
        "people_needed": draft.people_needed,
        "people_needed_unlimited": draft.people_needed_unlimited,
        "task_type": draft.task_type,
        "responsible_vertical_id": draft.responsible_vertical_id,
        "affected_vertical_ids": list(draft.affected_vertical_ids),
        "attributes": [
            {"key": key, "value": value} for key, value in draft.attributes
        ],
        "revision_number": draft.revision_number,
    }


def _message_payload(message: ReviewMessage) -> dict[str, object]:
    """The reviewer view of one source message (the one content exception)."""
    return {
        "message_id": message.message_id,
        "sender_person_id": message.sender_person_id,
        "sender_name": message.sender_name,
        "event_timestamp": message.event_timestamp,
        "content": message.content,
        "reply_reference": message.reply_reference,
        "is_primary": message.is_primary,
    }


def _provenance_value(value: object) -> object:
    """Render one provenance value with the same allow-lists as the draft."""
    if isinstance(value, EffectiveAssignee):
        return _assignee_payload(value)
    if isinstance(value, (tuple, list)):
        return [_provenance_value(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _provenance_value(item) for key, item in value.items()}
    return value


def _provenance_payload(field: FieldProvenance) -> dict[str, object]:
    return {
        "field": field.field,
        "original": _provenance_value(field.original),
        "effective": _provenance_value(field.effective),
        "edited": field.edited,
    }


def proposal_review_payload(view: ProposalReviewView) -> dict[str, object]:
    """The reviewer presentation view (FR-REV-02); content leaves only here."""
    return {
        "proposal_id": view.proposal_id,
        "ptype": view.ptype,
        "review_state": view.review_state,
        "reviewer_person_id": view.reviewer_person_id,
        "reviewer_name": view.reviewer_name,
        "source_vertical_id": view.source_vertical_id,
        "bucket_id": view.bucket_id,
        "group_id": view.group_id,
        "primary_message": _message_payload(view.primary_message),
        "context_messages": [
            _message_payload(message) for message in view.context_messages
        ],
        "draft": _draft_payload(view.draft),
        "field_provenance": [
            _provenance_payload(field) for field in view.field_provenance
        ],
        "generated_at": view.generated_at,
        "model_id": view.model_id,
        "model_version": view.model_version,
        "prompt_version": view.prompt_version,
    }


def edit_result_payload(result: EditResult) -> dict[str, object]:
    """One appended revision: what changed, never a whole proposal row."""
    return {
        "proposal_id": result.proposal_id,
        "revision_number": result.revision_number,
        "changed_fields": list(result.changed_fields),
        "draft": _draft_payload(result.draft),
    }


def accept_result_payload(result: AcceptResult) -> dict[str, object]:
    """The materialized entity handle and whether this call created it."""
    return {
        "proposal_id": result.proposal_id,
        "ptype": result.ptype,
        "entity_id": result.entity_id,
        "created": result.created,
        "approval_state": result.approval_state,
        "notification_count": result.notification_count,
    }


def reject_result_payload(result: RejectResult) -> dict[str, object]:
    """The stored rejection decision; the proposal itself is kept."""
    return {
        "proposal_id": result.proposal_id,
        "decision_id": result.decision_id,
        "note": result.note,
        "created": result.created,
    }


# ---------------------------------------------------------------------------
# W4: approvals, notifications, push endpoints and admin read models
# ---------------------------------------------------------------------------


def _approval_age_seconds(now: str, created_at: str) -> int:
    """Elapsed seconds since the request was raised; never negative."""
    try:
        started = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        current = datetime.fromisoformat(now.replace("Z", "+00:00"))
    except ValueError:
        return 0
    if started.tzinfo is None:
        started = started.replace(tzinfo=UTC)
    if current.tzinfo is None:
        current = current.replace(tzinfo=UTC)
    seconds = (current.astimezone(UTC) - started.astimezone(UTC)).total_seconds()
    return max(0, int(seconds))


def approval_payload(
    view: ApprovalView,
    *,
    now: str | None = None,
    stale_after_seconds: int | None = None,
) -> dict[str, object]:
    """One approver-safe request projection (NFR-SEC-03(c)).

    Deliberately excludes source message content, bucket data and roster
    personal data; the description and the requester's note are the only text.
    ``elapsed_seconds`` and the policy-owned ``stale`` marker are supplied when
    the caller has the request clock; they never invent a deadline.
    """
    elapsed_seconds = 0 if now is None else _approval_age_seconds(now, view.created_at)
    stale = (
        view.decision is None
        and stale_after_seconds is not None
        and elapsed_seconds > stale_after_seconds
    )
    return {
        "request_id": view.request_id,
        "task_id": view.task_id,
        "requester_person_id": view.requester_person_id,
        "requester_name": view.requester_name,
        "request_message": view.request_message,
        "responsible_vertical_id": view.responsible_vertical_id,
        "responsible_vertical_name": view.responsible_vertical_name,
        "source_vertical_id": view.source_vertical_id,
        "source_vertical_name": view.source_vertical_name,
        "task_description": view.task_description,
        "task_type": view.task_type,
        "assignment_mode": view.assignment_mode,
        "people_needed": view.people_needed,
        "people_needed_unlimited": view.people_needed_unlimited,
        "created_at": view.created_at,
        "elapsed_seconds": elapsed_seconds,
        "stale": stale,
        "decision": view.decision,
        "decision_message": view.decision_message,
        "can_decide": view.can_decide,
        "escalation": _escalation_summary_payload(view.escalation),
    }


def decision_payload(result: DecisionResult) -> dict[str, object]:
    """The observed decision outcome; ``changed`` says whether it was new."""
    return {
        "request_id": result.request_id,
        "task_id": result.task_id,
        "decision": result.decision,
        "message": result.message,
        "decided_by": result.decided_by,
        "decided_at": result.decided_at,
        "changed": result.changed,
        "notified": result.notified,
    }


def notification_payload(view: NotificationView) -> dict[str, object]:
    """One notification rendered from the current domain state (FR-NOT-03)."""
    return {
        "notification_id": view.notification_id,
        "event_type": view.event_type,
        "title": view.title,
        "body": view.body,
        "deep_link": view.deep_link,
        "created_at": view.created_at,
        "read_at": view.read_at,
    }


def push_endpoint_payload(endpoint_id: int, *, active: bool) -> dict[str, object]:
    """The endpoint handle only; the push token is never echoed."""
    return {"endpoint_id": endpoint_id, "active": active}


def _mask_export_value(value: object) -> object:
    """Recursively mask personal-data shapes in evaluation export values."""
    if isinstance(value, str):
        return mask_pii(value)
    if isinstance(value, list):
        return [_mask_export_value(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _mask_export_value(item) for key, item in value.items()}
    return value


def eval_proposal_payload(item: EvalProposal) -> dict[str, object]:
    """One labelled proposal for the Admin evaluation export (FR-REV-08)."""
    return {
        "proposal_id": item.proposal_id,
        "ptype": item.ptype,
        "review_state": item.review_state,
        "decision": item.decision,
        "decided_by": item.decided_by,
        "decided_at": item.decided_at,
        "note": None if item.note is None else mask_pii(item.note),
        "revisions": [
            {
                "revision_number": revision.revision_number,
                "person_id": revision.person_id,
                "changed_fields": list(revision.changed_fields),
                "changed_at": revision.changed_at,
            }
            for revision in item.revisions
        ],
        "generated_final_delta": [
            {
                "field": delta.field,
                "generated": _mask_export_value(
                    _provenance_value(delta.generated)
                ),
                "final": _mask_export_value(_provenance_value(delta.final)),
            }
            for delta in item.generated_final_delta
        ],
    }

# ---------------------------------------------------------------------------
# W6: hierarchy-visible people and role dashboards
# ---------------------------------------------------------------------------


def visible_person_payload(
    person: PersonRecord, fields: frozenset[str]
) -> dict[str, object]:
    """One person projection containing exactly the permitted fields.

    A field the caller may not see is absent, not ``null`` (NFR-SEC-03): the
    allow-list is the serializer's, and it never widens it.
    """
    payload: dict[str, object] = {}
    if "id" in fields:
        payload["id"] = person.person_id
    if "name" in fields:
        payload["name"] = person.name
    if "role" in fields:
        payload["role"] = person.role
    if "vertical_ids" in fields:
        payload["vertical_ids"] = list(person.vertical_ids)
    if "phone" in fields:
        payload["phone"] = person.phone
    return payload


def self_person_payload(
    person: PersonRecord, fields: frozenset[str]
) -> dict[str, object]:
    """The caller's own identity for ``GET /me`` (self is always visible)."""
    payload = visible_person_payload(person, fields)
    payload["discord_linked"] = person.discord_linked
    return payload


def _assignee_view_payload(view: AssigneeView) -> dict[str, object]:
    return {
        "person": visible_person_payload(view.person, view.fields),
        "agreement": view.agreement,
        "work_status": view.work_status,
        "cancelled": view.cancelled,
    }


def task_progress_payload(view: TaskProgressView) -> dict[str, object]:
    """One task plus its per-assignee progress (FR-TSK-07)."""
    return {
        "task": task_payload(view.task),
        "assignees": [
            _assignee_view_payload(assignee) for assignee in view.assignees
        ],
    }


def _review_queue_payload(item: ReviewQueueItem) -> dict[str, object]:
    """One pending proposal in the reviewer's queue; no message content."""
    return {
        "proposal_id": item.proposal_id,
        "ptype": item.ptype,
        "description": item.description,
        "source_vertical_id": item.source_vertical_id,
        "generated_at": item.generated_at,
    }


def _visible_people_payload(
    people: tuple[VisiblePerson, ...],
) -> list[dict[str, object]]:
    return [
        visible_person_payload(person.person, person.fields) for person in people
    ]


def dashboard_volunteer_payload(view: VolunteerDashboard) -> dict[str, object]:
    """FR-UI-02: own tasks, claimable open tasks, own notifications."""
    return {
        "tasks": [task_payload(task) for task in view.tasks],
        "open_tasks": [task_payload(task) for task in view.open_tasks],
        "notifications": [
            notification_payload(item) for item in view.notifications
        ],
        "counts": dict(view.counts),
        "attention": dict(view.attention),
        "has_more": dict(view.has_more),
    }


def dashboard_ah_payload(view: AHDashboard) -> dict[str, object]:
    """FR-UI-03: review queue, created tasks with progress, people, approvals."""
    return {
        "review_queue": [
            _review_queue_payload(item) for item in view.review_queue
        ],
        "created_tasks": [
            task_progress_payload(item) for item in view.created_tasks
        ],
        "volunteers": _visible_people_payload(view.volunteers),
        "approvals": [approval_payload(item) for item in view.approvals],
        "counts": dict(view.counts),
        "attention": dict(view.attention),
        "has_more": dict(view.has_more),
    }


def dashboard_head_payload(view: HeadDashboard) -> dict[str, object]:
    """FR-UI-04: the vertical's tasks/people plus affected cross-vertical work."""
    return {
        "review_queue": [
            _review_queue_payload(item) for item in view.review_queue
        ],
        "tasks": [task_progress_payload(item) for item in view.tasks],
        "people": _visible_people_payload(view.people),
        "approvals": [approval_payload(item) for item in view.approvals],
        "cross_vertical_tasks": [
            task_payload(task) for task in view.cross_vertical_tasks
        ],
        "counts": dict(view.counts),
        "attention": dict(view.attention),
        "has_more": dict(view.has_more),
    }


def festival_overview_payload(view: FestivalOverview) -> dict[str, object]:
    """The aggregate festival glance; no task details or volunteer identities."""
    return {
        "verticals": [
            {
                "vertical_id": vertical.vertical_id,
                "name": vertical.name,
                "heads": [
                    {"person_id": person_id, "name": name}
                    for person_id, name in vertical.heads
                ],
                "task_progress": dict(vertical.task_progress),
            }
            for vertical in view.verticals
        ]
    }


def festival_heads_directory_payload(
    view: FestivalHeadsDirectory,
) -> dict[str, object]:
    """The organization-wide active Heads directory, including phone."""
    return {
        "heads": [
            {
                "person_id": head.person_id,
                "name": head.name,
                "phone": head.phone,
                "verticals": [
                    {"vertical_id": vertical_id, "name": name}
                    for vertical_id, name in head.verticals
                ],
            }
            for head in view.heads
        ]
    }


def ah_contacts_payload(
    vertical_id: int, contacts: tuple[dict[str, object], ...]
) -> dict[str, object]:
    """Explicit FC/FCO single-vertical AH contact allow-list."""
    return {
        "vertical_id": vertical_id,
        "ah_contacts": [
            {
                "person_id": contact["person_id"],
                "name": contact["name"],
                "phone": contact["phone"],
            }
            for contact in contacts
        ],
    }


def _pending_request_payload(item: PendingRequestView) -> dict[str, object]:
    """One pending cross-vertical request; the description/note only (NFR-SEC-03)."""
    return {
        "request_id": item.request_id,
        "task_id": item.task_id,
        "requester_person_id": item.requester_person_id,
        "requester_name": item.requester_name,
        "request_message": item.request_message,
        "source_vertical_id": item.source_vertical_id,
        "source_vertical_name": item.source_vertical_name,
        "responsible_vertical_id": item.responsible_vertical_id,
        "responsible_vertical_name": item.responsible_vertical_name,
        "task_description": item.task_description,
        "created_at": item.created_at,
        "elapsed_seconds": item.elapsed_seconds,
        "stale": item.stale,
    }


def _decided_request_payload(item: DecidedRequestView) -> dict[str, object]:
    """One decided cross-vertical request with its decision actor."""
    return {
        "request_id": item.request_id,
        "task_id": item.task_id,
        "decision": item.decision,
        "decision_message": item.decision_message,
        "decider_person_id": item.decider_person_id,
        "decider_name": item.decider_name,
        "decider_role": item.decider_role,
        "decided_at": item.decided_at,
    }


def _outstanding_task_payload(item: OutstandingTaskView) -> dict[str, object]:
    """Aggregate progress only: never a volunteer name or contact (S2b)."""
    return {
        "task_id": item.task_id,
        "description": item.description,
        "source_vertical_id": item.source_vertical_id,
        "source_vertical_name": item.source_vertical_name,
        "responsible_vertical_id": item.responsible_vertical_id,
        "responsible_vertical_name": item.responsible_vertical_name,
        "approval_state": item.approval_state,
        "assignment_mode": item.assignment_mode,
        "people_needed": item.people_needed,
        "people_needed_unlimited": item.people_needed_unlimited,
        "accepted_count": item.accepted_count,
        "completed_count": item.completed_count,
        "created_at": item.created_at,
        "elapsed_seconds": item.elapsed_seconds,
    }


def coordination_tracking_payload(
    view: CoordinationTracking,
) -> dict[str, object]:
    """The FCO tracking read model; outstanding means undecided/incomplete."""
    return {
        "pending_requests": [
            _pending_request_payload(item) for item in view.pending_requests
        ],
        "decided_requests": [
            _decided_request_payload(item) for item in view.decided_requests
        ],
        "outstanding_tasks": [
            _outstanding_task_payload(item) for item in view.outstanding_tasks
        ],
    }


def coordination_task_detail_payload(
    detail: CoordinationTaskDetail,
) -> dict[str, object]:
    """Read-only FCO cross-vertical task detail; zero volunteer names or contacts."""
    return {
        "task_id": detail.task_id,
        "description": detail.description,
        "source_vertical_id": detail.source_vertical_id,
        "source_vertical_name": detail.source_vertical_name,
        "responsible_vertical_id": detail.responsible_vertical_id,
        "responsible_vertical_name": detail.responsible_vertical_name,
        "creator": {
            "person_id": detail.creator.person_id,
            "name": detail.creator.name,
            "role": detail.creator.role,
        },
        "approval_state": detail.approval_state,
        "cancellation": detail.cancellation,
        "assignment_mode": detail.assignment_mode,
        "people_needed": detail.people_needed,
        "people_needed_unlimited": detail.people_needed_unlimited,
        "created_at": detail.created_at,
        "approval_request": (
            None
            if detail.approval_request is None
            else {
                "request_id": detail.approval_request.request_id,
                "decision": detail.approval_request.decision,
                "decision_message": detail.approval_request.decision_message,
                "decider_name": detail.approval_request.decider_name,
                "decider_role": detail.approval_request.decider_role,
                "decided_at": detail.approval_request.decided_at,
                "created_at": detail.approval_request.created_at,
                "stale": detail.approval_request.stale,
            }
        ),
        "work_status_counts": {
            "accepted": detail.work_status_counts.accepted,
            "not_started": detail.work_status_counts.not_started,
            "in_progress": detail.work_status_counts.in_progress,
            "completed": detail.work_status_counts.completed,
        },
        "state_history": [
            {
                "id": item.id,
                "field_name": item.field_name,
                "old_value": item.old_value,
                "new_value": item.new_value,
                "reason": item.reason,
                "changed_at": item.changed_at,
            }
            for item in detail.state_history
        ],
        "escalation": (
            None
            if detail.escalation is None
            else {
                "id": detail.escalation.id,
                "title": detail.escalation.title,
                "status": detail.escalation.status,
                "raised_at": detail.escalation.raised_at,
            }
        ),
    }


def nudge_payload(result: NudgeResult) -> dict[str, object]:
    """The observed nudge outcome; skipped recipients are still cooling down."""
    return {
        "item_type": result.item_type,
        "item_id": result.item_id,
        "nudged_person_ids": list(result.nudged_person_ids),
        "skipped_person_ids": list(result.skipped_person_ids),
        "notified": result.notified,
    }


def festival_task_payload(task: FestivalTaskView) -> dict[str, object]:
    """One festival task with assigner/assignee identity and cancellation facts."""
    return {
        "id": task.id,
        "assigner": {
            "person_id": task.assigner_person_id,
            "name": task.assigner_name,
            "role": task.assigner_role,
        },
        "assignee": {
            "person_id": task.assignee_person_id,
            "name": task.assignee_name,
            "role": task.assignee_role,
        },
        "description": task.description,
        "status": task.status,
        "cancellation_reason": task.cancellation_reason,
        "cancelled_by_person_id": task.cancelled_by_person_id,
        "cancelled_at": task.cancelled_at,
        "created_at": task.created_at,
        "updated_at": task.updated_at,
    }


def festival_announcement_payload(
    announcement: FestivalAnnouncementView,
) -> dict[str, object]:
    """Direct festival announcement allow-list for feed and sent views."""
    return {
        "id": announcement.id,
        "sender_person_id": announcement.sender_person_id,
        "sender_name": announcement.sender_name,
        "content": announcement.content,
        "published_at": announcement.published_at,
        "vertical_ids": list(announcement.vertical_ids),
    }


def festival_task_list_payload(
    tasks: tuple[FestivalTaskView, ...],
) -> dict[str, object]:
    """The caller-scoped festival-task list; no cross-owner rows."""
    return {"festival_tasks": [festival_task_payload(task) for task in tasks]}


def team_payload(view: TeamView) -> dict[str, object]:
    """FR-UI-03/04/11: the hierarchy level with Google display name and phone."""
    return {
        "members": [
            {
                "person_id": member.person_id,
                "name": member.name,
                "role": member.role,
                "google_display_name": member.google_display_name,
                "phone": member.phone,
            }
            for member in view.members
        ]
    }


def person_tasks_payload(view: PersonTasks) -> dict[str, object]:
    """CR3: one subordinate's current tasks, explicit allow-list only."""
    return {
        "person_id": view.person_id,
        "tasks": [
            {
                "id": task.task_id,
                "description": task.description,
                "status": task.status,
                "vertical": (
                    None
                    if task.vertical_id is None
                    else {"id": task.vertical_id, "name": task.vertical_name}
                ),
                "task_state": task.task_state,
                "assignment_status": task.assignment_status,
            }
            for task in view.tasks
        ],
    }


def backlog_payload(summary: BacklogSummary) -> dict[str, object]:
    """NFR-REL-06: unprocessed count, oldest age and the per-group reading."""
    return {
        "unprocessed_buckets": summary.unprocessed_buckets,
        "unassigned_messages": summary.unassigned_messages,
        "oldest_age_seconds": summary.oldest_age_seconds,
        "groups": [
            {
                "group_id": group.group_id,
                "unprocessed_buckets": group.unprocessed_buckets,
                "unassigned_messages": group.unassigned_messages,
                "buckets_by_state": dict(group.buckets_by_state),
                "oldest_unprocessed_bucket_id": (
                    group.oldest_unprocessed_bucket_id
                ),
                "oldest_unprocessed_anchor": group.oldest_unprocessed_anchor,
                "progress_to": group.progress_to,
                "age_event_seconds": group.age_event_seconds,
            }
            for group in summary.groups
        ],
    }


def dashboard_admin_payload(view: AdminDashboard) -> dict[str, object]:
    """FR-UI-05 festival counts and the backlog, with the stop/resume flags."""
    return {
        "messages": {
            "total": view.messages_total,
            "last_24h": view.messages_last_24h,
            "unknown_sender_last_24h": view.messages_unknown_sender_last_24h,
        },
        "buckets": dict(view.buckets_by_state),
        "relevance": {
            "relevant": view.relevance_relevant,
            "irrelevant": view.relevance_irrelevant,
            "failed": view.relevance_failed,
            "unclassified": view.relevance_unclassified,
        },
        "proposals": {
            "pending_review": view.proposals_pending_review,
            "accepted": view.proposals_accepted,
            "rejected": view.proposals_rejected,
        },
        "tasks": {
            "total": view.tasks_total,
            "by_status": dict(view.tasks_by_status),
            "by_vertical": [
                {
                    "vertical_id": counts.vertical_id,
                    "total": counts.total,
                    "by_status": dict(counts.by_status),
                }
                for counts in view.tasks_by_vertical
            ],
        },
        "notifications": {
            "pending": view.notifications_pending,
            "delivered": view.notifications_delivered,
            "retrying": view.notifications_retrying,
            "exhausted": view.notifications_exhausted,
            "no_endpoint": view.notifications_no_endpoint,
        },
        "backlog": {
            "unprocessed_buckets": view.backlog_unprocessed_buckets,
            "oldest_age_seconds": view.backlog_oldest_age_seconds,
        },
        "otp": {
            "failed_last_24h": view.otp_failures_last_24h,
        },
        "system": {
            "processing_paused": view.processing_paused,
            "delivery_paused": view.delivery_paused,
        },
    }


def system_payload(state: SystemState) -> dict[str, object]:
    """The two operator switches as two booleans (owner decision C)."""
    return {
        "processing_paused": state.processing_paused,
        "delivery_paused": state.delivery_paused,
    }
