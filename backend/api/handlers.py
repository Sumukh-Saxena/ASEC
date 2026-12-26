"""Thin route handlers over the domain services (W2/W3; plan §4.2/§4.3).

Each handler parses one validated body, authorizes the route through
:mod:`backend.api.matrix`, calls one domain service with the request's single
connection and instant, and serializes the result. No handler holds state
between requests, none reads a global connection, and none decides ownership or
visibility on its own: the service does that against the database.

Handlers are plain ``def`` (W3 deviation from plan §4.2.4). The framework runs
them in its worker thread, so a blocking SQLite call or a blocking sender never
stops the event loop. The connection for the handler body is opened, used and
closed inside that same thread by :func:`_request_state`; the authentication
dependency opens and closes its own connection in its own thread. SQLite's
default same-thread enforcement is never relaxed.

Mutating routes accept the owner-A2 ``Idempotency-Key`` header. When it is
present, :func:`_run_mutation` stores the exact 2xx body and replays it
byte-for-byte on a retry with the same key.
"""

from __future__ import annotations

import html
import ipaddress
import json
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import parse_qs

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from backend import (
    approvals,
    auth,
    coordination,
    dashboards,
    discord_interactions,
    discord_oauth,
    festival_announcements,
    festival_escalations,
    festival_tasks,
    leave_requests,
    notification_delivery,
    privacy,
    review,
    system_control,
    team,
    visibility,
    volunteer_roster,
)
from backend import tasks as task_service
from backend.api import idempotency, read_models
from backend.api.client_address import (
    ClientAddressError,
    address_hmac,
    resolve_client_address,
)
from backend.api.errors import ApiError
from backend.api.matrix import (
    RouteAuthorizationError,
    authorize_proposal_acceptance,
    authorize_route,
)
from backend.api.serializers import (
    accept_result_payload,
    ah_contacts_payload,
    approval_payload,
    backlog_payload,
    coordination_task_detail_payload,
    coordination_tracking_payload,
    dashboard_admin_payload,
    dashboard_ah_payload,
    dashboard_head_payload,
    dashboard_volunteer_payload,
    decision_payload,
    delegation_payload,
    delegations_payload,
    edit_result_payload,
    eval_proposal_payload,
    festival_announcement_payload,
    festival_heads_directory_payload,
    festival_overview_payload,
    festival_task_list_payload,
    festival_task_payload,
    notification_payload,
    nudge_payload,
    person_tasks_payload,
    proposal_review_payload,
    push_endpoint_payload,
    reject_result_payload,
    self_person_payload,
    session_payload,
    system_payload,
    task_history_payload,
    task_payload,
    task_progress_payload,
    team_payload,
    visible_person_payload,
)
from backend.api.source_rate_limit import consume_source_attempt
from backend.auth import AuthenticatedPerson
from backend.db.connection import connect_readonly, transaction
from backend.db.identity import IdentityError, check_profile_database, read_identity
from backend.db.migrations import MigrationError, schema_is_current
from backend.deployment import (
    ENVIRONMENT_TESTING,
    is_profile_config,
    profile_expectation,
)
from backend.heartbeat import ProcessName, read_heartbeat
from backend.review import AssigneeSelection, ProposalEdit
from backend.tasks import TaskEdit


@dataclass
class RequestState:
    """What one handler may use: one open connection and one instant."""

    connection: sqlite3.Connection
    now: str


class GoogleSignInBody(BaseModel):
    """``POST /auth/google``; Firebase Google ID token exchange."""

    model_config = ConfigDict(extra="forbid")

    id_token: str = Field(min_length=1, max_length=8192)


class DevLoginBody(BaseModel):
    """``POST /auth/dev-login``; local-only dev bypass."""

    model_config = ConfigDict(extra="forbid")

    roll_number: str = Field(min_length=1, max_length=64)
    secret: str = Field(min_length=1, max_length=256)


class PhoneUpdateBody(BaseModel):
    """``POST /me/phone`` (FR-ROS-08): canonical E.164 phone, default +91."""

    model_config = ConfigDict(extra="forbid")

    phone: str = Field(min_length=7, max_length=24)


class ConsentRequestBody(BaseModel):
    """The caller may accept only a version, never choose a person."""

    model_config = ConfigDict(extra="forbid")

    notice_version: str = Field(min_length=1, max_length=128)


class PrivacyNoticeResponse(BaseModel):
    """The exact configured text and version exposed to any caller."""

    version: str
    text: str


class ConsentStatusResponse(BaseModel):
    """The current required version and the caller's latest acceptance."""

    required_version: str | None
    accepted_version: str | None
    accepted_at: str | None


class ConsentRecordResponse(BaseModel):
    """The public acceptance fields returned by a successful POST."""

    accepted_version: str
    accepted_at: str


class ReadinessResponse(BaseModel):
    status: Literal["ready"]


class ReadinessFailureResponse(BaseModel):
    status: Literal["not_ready"]
    reasons: list[
        Literal[
            "DATABASE_UNREACHABLE",
            "SCHEMA_NOT_MIGRATED",
            "WORKER_HEARTBEAT_STALE",
            "DELIVERY_HEARTBEAT_STALE",
        ]
    ]


class AgreementBody(BaseModel):
    """``POST /tasks/{id}/agreement`` (FR-TSK-03/05)."""

    model_config = ConfigDict(extra="forbid")

    agreement: str = Field(min_length=1, max_length=16)
    assignee_person_id: int | None = Field(default=None, ge=1)


class StatusBody(BaseModel):
    """``POST /tasks/{id}/status`` (FR-TSK-06/07)."""

    model_config = ConfigDict(extra="forbid")

    status: str = Field(min_length=1, max_length=16)
    assignee_person_id: int | None = Field(default=None, ge=1)


class TaskEditBody(BaseModel):
    """``PATCH /tasks/{id}``; ``expected_version`` makes the edit optimistic."""

    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    description: str | None = None
    people_needed: int | None = Field(default=None, ge=1)
    attributes: dict[str, str | None] | None = None


class CreateTaskBody(BaseModel):
    """``POST /tasks``: direct creation by FC/FCO/Head/AH (owner 2026-12-24)."""

    model_config = ConfigDict(extra="forbid")

    source_vertical_id: int | None = Field(default=None, ge=1)
    task_type: Literal["INTERNAL", "CROSS_VERTICAL", "FESTIVAL"] = "INTERNAL"
    assignment_mode: Literal["EXPLICIT", "OPEN"]
    description: str = Field(min_length=1, max_length=2000)
    assignee_person_ids: list[int] = Field(default_factory=list)
    people_needed: int | None = Field(default=None, ge=1)
    people_needed_unlimited: bool = False
    responsible_vertical_id: int | None = Field(default=None, ge=1)
    affected_vertical_ids: list[int] = Field(default_factory=list)
    attributes: dict[str, str | None] = Field(default_factory=dict)
    request_message: str | None = Field(default=None, max_length=1000)


class ReassignBody(BaseModel):
    """``POST /tasks/{id}/reassign`` (FR-TSK-10)."""

    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    add: list[int] = Field(default_factory=list)
    remove: list[int] = Field(default_factory=list)


class CancelBody(BaseModel):
    """``POST /tasks/{id}/cancel`` (FR-TSK-08)."""

    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=200)


class DeclineBody(BaseModel):
    """``POST /tasks/{id}/decline``: receiving Head declines a Head task."""

    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=1000)


class DelegationBody(BaseModel):
    """``POST /tasks/{id}/delegations`` (owner 2026-12-24)."""

    model_config = ConfigDict(extra="forbid")

    recipient_person_ids: list[int] = Field(min_length=1)
    source_delegation_id: int | None = Field(default=None, ge=1)
    client_request_id: str | None = Field(default=None, max_length=200)
    note: str | None = Field(default=None, max_length=1000)


class DelegationAgreementBody(BaseModel):
    """``POST /delegations/{id}/agreement``."""

    model_config = ConfigDict(extra="forbid")

    agreement: str = Field(min_length=1, max_length=16)


class DelegationStatusBody(BaseModel):
    """``POST /delegations/{id}/status``."""

    model_config = ConfigDict(extra="forbid")

    status: str = Field(min_length=1, max_length=16)


class DelegationCancelBody(BaseModel):
    """``POST /delegations/{id}/cancel``."""

    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=1000)


class DelegationReassignBody(BaseModel):
    """``POST /delegations/{id}/reassign``."""

    model_config = ConfigDict(extra="forbid")

    recipient_person_id: int = Field(ge=1)
    client_request_id: str | None = Field(default=None, max_length=200)
    note: str | None = Field(default=None, max_length=1000)


class AssigneeBody(BaseModel):
    """One reviewer-supplied assignee in ``POST /proposals/{id}/edits``."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=200)
    person_id: int | None = Field(default=None, ge=1)


class ProposalEditBody(BaseModel):
    """``POST /proposals/{id}/edits``; supplied fields only are applied (A2)."""

    model_config = ConfigDict(extra="forbid")

    expected_revision_number: int = Field(ge=0)
    description: str | None = None
    assignment_mode: str | None = None
    assignees: list[AssigneeBody] | None = None
    people_needed: int | None = Field(default=None, ge=1)
    people_needed_unlimited: int | None = Field(default=None, ge=0, le=1)
    task_type: str | None = None
    responsible_vertical_id: int | None = Field(default=None, ge=1)
    affected_vertical_ids: list[int] | None = None
    attributes: dict[str, str | None] | None = None


class AcceptBody(BaseModel):
    """``POST /proposals/{id}/accept`` (FR-REV-05)."""

    model_config = ConfigDict(extra="forbid")

    expected_revision_number: int = Field(ge=0)
    note: str | None = Field(default=None, max_length=1000)
    request_message: str | None = Field(default=None, max_length=1000)


class RejectBody(BaseModel):
    """``POST /proposals/{id}/reject`` (FR-REV-07)."""

    model_config = ConfigDict(extra="forbid")

    note: str | None = Field(default=None, max_length=1000)


class DecisionBody(BaseModel):
    """``POST /approvals/{id}/decision`` (FR-XV-04)."""

    model_config = ConfigDict(extra="forbid")

    decision: str = Field(min_length=1, max_length=16)
    message: str | None = Field(default=None, max_length=1000)


class ApprovalOverrideBody(BaseModel):
    """``POST /approvals/{id}/override``: FCO reopens a DENIED request."""

    model_config = ConfigDict(extra="forbid")

    decision: str = Field(default="APPROVED", min_length=1, max_length=16)
    message: str | None = Field(default=None, max_length=1000)


class NudgeBody(BaseModel):
    """``POST /coordination/nudges`` (S2b): one explicit item nudge."""

    model_config = ConfigDict(extra="forbid")

    item_type: Literal["APPROVAL_REQUEST", "TASK"]
    item_id: int = Field(ge=1)


class FestivalEscalationRaiseBody(BaseModel):
    """One eligible cross-vertical task/request, a required title and an
    optional description."""

    model_config = ConfigDict(extra="forbid")

    item_type: Literal["APPROVAL_REQUEST", "TASK"]
    item_id: int = Field(ge=1)
    title: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=1000)


class FestivalEscalationStatusBody(BaseModel):
    """One forward status transition handled by an FCO."""

    model_config = ConfigDict(extra="forbid")

    status: Literal[
        "RECEIVED", "UNDER_REVIEW", "COORDINATION_IN_PROGRESS", "RESOLVED"
    ]
    note: str | None = None


class FestivalEscalationActionBody(BaseModel):
    """One append-only coordination note handled by an FCO."""

    model_config = ConfigDict(extra="forbid")

    details: str = Field(min_length=1, max_length=1000)


class FestivalTaskCreateBody(BaseModel):
    """``POST /festival-tasks`` (S2c): one FC festival-level assignment."""

    model_config = ConfigDict(extra="forbid")

    assignee_person_id: int = Field(ge=1)
    description: str = Field(min_length=1, max_length=2000)


class FestivalTaskStatusBody(BaseModel):
    """``POST /festival-tasks/{task_id}/status`` (S2c)."""

    model_config = ConfigDict(extra="forbid")

    status: str = Field(min_length=1, max_length=16)


class FestivalTaskCancelBody(BaseModel):
    """``POST /festival-tasks/{task_id}/cancel``; the reason stays optional."""

    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=200)


class FestivalAnnouncementBody(BaseModel):
    """``POST /festival-announcements`` with a strict, explicit audience."""

    model_config = ConfigDict(extra="forbid")

    content: str = Field(min_length=1, max_length=4000)
    vertical_ids: list[int] | None = Field(default=None, min_length=1)
    all_verticals: bool = False


class PushEndpointBody(BaseModel):
    """``POST /push-endpoints``; the token is accepted, never echoed."""

    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=1, max_length=4096)
    provider: Literal["FCM"] = "FCM"


class LeaveRequestCreateBody(BaseModel):
    """``POST /leave-requests`` (FR-ROS-07)."""

    model_config = ConfigDict(extra="forbid")

    vertical_id: int = Field(ge=1)
    reason: str | None = Field(default=None, max_length=500)


class LeaveRequestDecisionBody(BaseModel):
    """``POST /leave-requests/{request_id}/decision`` (FR-ROS-07)."""

    model_config = ConfigDict(extra="forbid")

    decision: Literal["APPROVED", "DECLINED"]
    note: str | None = Field(default=None, max_length=500)


class AddVolunteerBody(BaseModel):
    """``POST /team/volunteers`` (FR-ROS-04): name and roll number only."""

    model_config = ConfigDict(extra="forbid")

    vertical_id: int = Field(ge=1)
    name: str = Field(min_length=1, max_length=200)
    roll_number: str = Field(min_length=1, max_length=64)


class SystemControlBody(BaseModel):
    """``POST /admin/system/pause|resume`` (owner decision C)."""

    model_config = ConfigDict(extra="forbid")

    control: Literal["PROCESSING", "DELIVERY"]


router = APIRouter()

_DOMAIN_ERRORS = (
    task_service.TaskError,
    review.ReviewError,
    approvals.ApprovalError,
    coordination.CoordinationError,
    festival_tasks.FestivalTaskError,
    festival_announcements.FestivalAnnouncementError,
    festival_escalations.FestivalEscalationError,
    notification_delivery.NotificationError,
    team.TeamError,
    volunteer_roster.VolunteerRosterError,
    leave_requests.LeaveRequestError,
)


@contextmanager
def _request_state(request: Request) -> Iterator[RequestState]:
    """Open one connection for the handler body and close it on the same thread.

    A plain context manager, not a dependency: the framework may enter and exit
    a sync-generator dependency on different worker threads, and this is the one
    place that must not happen.
    """
    application = request.app
    connection: sqlite3.Connection = application.state.connection_factory()
    try:
        yield RequestState(
            connection=connection,
            now=str(application.state.now()),
        )
    finally:
        connection.close()


def bearer_token(request: Request) -> str:
    """Read ``Authorization: Bearer <token>``; anything else is a 401."""
    header = request.headers.get("authorization")
    if header is None:
        raise ApiError("UNAUTHENTICATED")
    parts = header.split()
    if len(parts) != 2 or parts[0].lower() != "bearer" or parts[1].strip() == "":
        raise ApiError("UNAUTHENTICATED")
    return parts[1]


def auth_error(error: auth.AuthError) -> ApiError:
    """Map a domain sign-in error onto the fixed table."""
    if error.reason == auth.REASON_RATE_LIMITED:
        return ApiError("RATE_LIMITED")
    if error.reason == auth.REASON_INVALID_REQUEST:
        return ApiError("INVALID_REQUEST")
    if error.reason == auth.REASON_UNKNOWN_PERSON:
        return ApiError("UNKNOWN_PERSON")
    if error.reason in {
        auth.REASON_INACTIVE_PERSON,
        auth.REASON_UID_MISMATCH,
        auth.REASON_DEV_LOGIN_DISABLED,
        auth.REASON_DOMAIN_NOT_ALLOWED,
        auth.REASON_INVALID_PROVIDER,
        auth.REASON_EMAIL_NOT_VERIFIED,
    }:
        return ApiError("FORBIDDEN")
    if error.reason == auth.REASON_AUTH_NOT_CONFIGURED:
        return ApiError("INTERNAL_ERROR")
    return ApiError("UNAUTHENTICATED")


def _is_loopback_client(request: Request) -> bool:
    client = request.client
    if client is None or not client.host:
        return False
    try:
        return ipaddress.ip_address(client.host).is_loopback
    except ValueError:
        return False


def _has_forwarding_headers(request: Request) -> bool:
    return any(
        header in {"forwarded", "x-real-ip"} or header.startswith("x-forwarded-")
        for header in request.headers
    )


def _consume_source_attempt(
    request: Request, state: RequestState, *, kind: str
) -> bool:
    """Rate-limit an auth request using the resolved direct/proxy client IP."""
    settings = request.app.state.source_rate_limit_settings
    client = request.client
    try:
        address = resolve_client_address(
            None if client is None else client.host,
            request.headers.get("x-forwarded-for"),
            trusted_proxies=request.app.state.trusted_proxy_cidrs,
        )
    except ClientAddressError as error:
        raise ApiError("INVALID_REQUEST") from error
    limit = settings.otp_limit if kind == "OTP_REQUEST" else settings.verify_limit
    return consume_source_attempt(
        state.connection,
        address_hash=address_hmac(address, settings.hmac_key),
        kind=kind,
        attempted_at=state.now,
        limit=limit,
        window_seconds=settings.window_seconds,
        max_active_records=settings.max_active_records,
    )


def require_person(request: Request) -> AuthenticatedPerson:
    """Bearer token -> ``authenticate`` -> the current roster person, or a 401.

    A plain ``def`` dependency: the framework runs it in a worker thread, and
    the connection it opens is used and closed in that same thread before the
    handler starts.
    """
    token = bearer_token(request)
    connection: sqlite3.Connection = request.app.state.connection_factory()
    try:
        person = auth.authenticate(connection, token, now=str(request.app.state.now()))
    except auth.AuthError as error:
        raise auth_error(error) from error
    finally:
        connection.close()
    # Attached for the access log and for later route-level defence in depth;
    # the value is the database row, never the request body.
    request.state.person_id = person.person_id
    return person


#: The dependency alias lives at module level because a call in a parameter
#: default is what ruff B008 forbids; ``Annotated`` keeps the annotation honest.
PersonDep = Annotated[AuthenticatedPerson, Depends(require_person)]


def _authorize(
    connection: sqlite3.Connection,
    person: AuthenticatedPerson,
    operation: str,
    subject_id: int | None = None,
) -> None:
    """One route-level authorization call per route (FR-AUT-01/06, AC-20)."""
    try:
        authorize_route(
            connection,
            person_id=person.person_id,
            operation=operation,
            subject_id=subject_id,
        )
    except RouteAuthorizationError as error:
        raise ApiError("FORBIDDEN") from error


def _authorize_acceptance(
    connection: sqlite3.Connection,
    person: AuthenticatedPerson,
    proposal_id: int,
) -> None:
    """The proposal-type refinement of PROPOSAL_ACCEPT (owner decision A)."""
    try:
        authorize_proposal_acceptance(
            connection,
            person_id=person.person_id,
            proposal_id=proposal_id,
        )
    except RouteAuthorizationError as error:
        raise ApiError("FORBIDDEN") from error


def _api_error(error: Exception) -> ApiError:
    """Map a domain exception onto the fixed table (EIR-02, NFR-SEC-01)."""
    if isinstance(error, task_service.StaleTaskVersionError):
        # FR-TSK-12 / AC-19: the 409 carries the current snapshot, built from
        # database rows by the serializer, never from the request.
        return ApiError("CONFLICT", {"task": task_payload(error.snapshot)})
    if isinstance(
        error,
        (
            task_service.TaskNotFoundError,
            review.ProposalNotFoundError,
            approvals.ApprovalNotFoundError,
            coordination.CoordinationNotFoundError,
            festival_tasks.FestivalTaskNotFoundError,
            festival_announcements.FestivalAnnouncementNotFoundError,
            festival_escalations.FestivalEscalationNotFoundError,
            notification_delivery.NotificationNotFoundError,
            volunteer_roster.VolunteerRosterNotFoundError,
            leave_requests.LeaveRequestNotFoundError,
        ),
    ):
        return ApiError("NOT_FOUND")
    if isinstance(
        error,
        (
            task_service.TaskAuthorizationError,
            review.ReviewAuthorizationError,
            approvals.ApprovalAuthorizationError,
            coordination.CoordinationAuthorizationError,
            festival_tasks.FestivalTaskAuthorizationError,
            festival_announcements.FestivalAnnouncementAuthorizationError,
            festival_escalations.FestivalEscalationAuthorizationError,
            notification_delivery.NotificationAuthorizationError,
            team.TeamAuthorizationError,
            volunteer_roster.VolunteerRosterAuthorizationError,
            leave_requests.LeaveRequestAuthorizationError,
        ),
    ):
        return ApiError("FORBIDDEN")
    if isinstance(
        error,
        (
            task_service.TaskStateError,
            task_service.TaskCapacityError,
            review.StaleRevisionError,
            review.TerminalStateError,
            review.NoChangesError,
            review.AcceptanceBlockedError,
            approvals.ApprovalConflictError,
            coordination.CoordinationIneligibleError,
            coordination.CoordinationCooldownError,
            festival_tasks.FestivalTaskStateError,
            festival_escalations.FestivalEscalationIneligibleError,
            festival_escalations.FestivalEscalationConflictError,
            volunteer_roster.VolunteerRosterConflictError,
            leave_requests.LeaveRequestConflictError,
        ),
    ):
        return ApiError("CONFLICT")
    if isinstance(
        error,
        (
            task_service.InvalidAgreementError,
            review.InvalidEditError,
            approvals.InvalidDecisionError,
            festival_tasks.InvalidFestivalTaskError,
            festival_announcements.InvalidFestivalAnnouncementError,
            festival_escalations.InvalidFestivalEscalationError,
            volunteer_roster.VolunteerRosterValidationError,
            leave_requests.LeaveRequestValidationError,
        ),
    ):
        return ApiError("INVALID_REQUEST")
    return ApiError("INTERNAL_ERROR")


def _execute(work: Callable[[], tuple[int, dict[str, Any]]]) -> tuple[int, dict[str, Any]]:
    """Run one service call, translating only known domain failures."""
    try:
        return work()
    except _DOMAIN_ERRORS as error:
        raise _api_error(error) from error


def _canonical(payload: dict[str, Any]) -> str:
    """The exact JSON text stored and replayed: one canonical encoding."""
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def _json_response(payload: dict[str, Any], status: int) -> Response:
    return Response(
        content=_canonical(payload),
        status_code=status,
        media_type="application/json",
    )


def _run_mutation(
    request: Request,
    state: RequestState,
    person: AuthenticatedPerson,
    operation: str,
    work: Callable[[], tuple[int, dict[str, Any]]],
) -> Response:
    """Run a mutating handler under the owner-A2 idempotency contract.

    Without the header nothing changes. With it, a replay returns the stored
    status and body without calling the service, a different request under the
    same key is a 422 ``IDEMPOTENCY_KEY_REUSED``, and only a 2xx is stored.

    A keyed mutation runs inside one outer ``BEGIN IMMEDIATE`` transaction:
    the replay lookup, the service's own (savepoint) transaction and the stored
    response either all commit together or not at all. Serializing keyed
    writers on the same database also means a concurrent request with the same
    key waits and then replays the winner instead of executing the work twice.
    A mapped domain/authorization failure still commits the outer transaction
    so a denial recorded after the failed service savepoint survives
    (FR-AUT-06), while the service's own writes were already rolled back.
    """
    raw_key = request.headers.get(idempotency.KEY_HEADER)
    if raw_key is None:
        status, payload = _execute(work)
        return _json_response(payload, status)

    settings = request.app.state.idempotency_settings
    key = idempotency.parse_key(raw_key, settings)
    digest = idempotency.request_hash(
        request.method, request.url.path, _raw_body(request)
    )
    stored_response: Response | None = None
    pending_error: ApiError | None = None
    status = 0
    body: str | None = None
    with transaction(state.connection):
        try:
            stored = idempotency.lookup(
                state.connection,
                person_id=person.person_id,
                route_key=operation,
                key=key,
                request_hash=digest,
                now=state.now,
            )
        except idempotency.IdempotencyKeyReused as error:
            raise ApiError("IDEMPOTENCY_KEY_REUSED") from error
        if stored is not None:
            stored_response = Response(
                content=stored.body,
                status_code=stored.status,
                media_type="application/json",
            )
        else:
            try:
                status, payload = _execute(work)
            except ApiError as error:
                # Commit the outer transaction below to preserve any denial
                # row recorded in its own savepoint after the failed service
                # transaction rolled back (FR-AUT-06).
                pending_error = error
            else:
                body = _canonical(payload)
                stored_now = idempotency.store(
                    state.connection,
                    person_id=person.person_id,
                    route_key=operation,
                    key=key,
                    request_hash=digest,
                    status=status,
                    body=body,
                    now=state.now,
                    settings=settings,
                )
                if not stored_now and 200 <= status < 300:
                    # Another request with the same key committed first (or
                    # the row is still live). Return the winner's stored
                    # response rather than this request's body.
                    try:
                        winner = idempotency.lookup(
                            state.connection,
                            person_id=person.person_id,
                            route_key=operation,
                            key=key,
                            request_hash=digest,
                            now=state.now,
                        )
                    except idempotency.IdempotencyKeyReused as error:
                        raise ApiError("IDEMPOTENCY_KEY_REUSED") from error
                    if winner is not None:
                        stored_response = Response(
                            content=winner.body,
                            status_code=winner.status,
                            media_type="application/json",
                        )
    if pending_error is not None:
        raise pending_error
    if stored_response is not None:
        return stored_response
    if body is None:
        raise ApiError("INTERNAL_ERROR")
    return Response(content=body, status_code=status, media_type="application/json")


def _raw_body(request: Request) -> bytes:
    """The bytes the middleware cached; empty when the route has no body."""
    value = getattr(request.state, "raw_body", b"")
    return value if isinstance(value, bytes) else b""


# ---------------------------------------------------------------------------
# Public routes and sign-in
# ---------------------------------------------------------------------------


@router.get("/healthz")
def healthz() -> dict[str, str]:
    """Public liveness probe: a constant, no detail, no database access."""
    return {"status": "ok"}


@router.get(
    "/readyz",
    response_model=ReadinessResponse,
    responses={503: {"model": ReadinessFailureResponse}},
)
def readyz(request: Request) -> Response | dict[str, str]:
    """Read-only readiness probe with stable reasons and no diagnostics."""
    reasons: list[str] = []
    database_value = request.app.state.database_path
    connection: sqlite3.Connection | None = None
    if not isinstance(database_value, str) or database_value.strip() == "":
        reasons.append("DATABASE_UNREACHABLE")
    else:
        database_connected = False
        try:
            connection = connect_readonly(Path(database_value))
            connection.execute("SELECT 1").fetchone()
            database_connected = True
        except (OSError, sqlite3.Error):
            reasons.append("DATABASE_UNREACHABLE")
        if database_connected and connection is not None:
            try:
                try:
                    if not schema_is_current(connection):
                        reasons.append("SCHEMA_NOT_MIGRATED")
                except (MigrationError, OSError, sqlite3.Error, TypeError, ValueError, KeyError):
                    reasons.append("SCHEMA_NOT_MIGRATED")
            finally:
                connection.close()

    settings = request.app.state.readiness_settings
    try:
        now = datetime.fromisoformat(str(request.app.state.now()).replace("Z", "+00:00"))
        if now.tzinfo is None or now.utcoffset() != UTC.utcoffset(now):
            raise ValueError("readiness clock is not UTC")
        now_utc = now.astimezone(UTC)
    except (TypeError, ValueError):
        now_utc = None

    heartbeat_checks: tuple[tuple[ProcessName, bool, str], ...] = (
        ("worker", settings.expect_worker, "WORKER_HEARTBEAT_STALE"),
        ("deliver", settings.expect_delivery, "DELIVERY_HEARTBEAT_STALE"),
    )
    for process, expected, reason in heartbeat_checks:
        if not expected:
            continue
        try:
            heartbeat = read_heartbeat(Path(database_value), process=process)
            timestamp = datetime.fromisoformat(heartbeat.timestamp)
            age = (
                float("inf")
                if now_utc is None
                else (now_utc - timestamp).total_seconds()
            )
            if age < 0 or age > heartbeat.interval_seconds * settings.stale_multiplier:
                reasons.append(reason)
        except (OSError, ValueError, TypeError):
            reasons.append(reason)

    if reasons:
        return JSONResponse(
            status_code=503,
            content={"status": "not_ready", "reasons": reasons},
        )
    return {"status": "ready"}


@router.post("/auth/google")
def google_sign_in(
    body: GoogleSignInBody,
    request: Request,
) -> dict[str, object]:
    """Exchange a verified Firebase Google ID token for one session token."""
    with _request_state(request) as state:
        if not _consume_source_attempt(request, state, kind="VERIFY"):
            raise ApiError("RATE_LIMITED")
        fest = request.app.state.fest_settings
        if not fest.allowed_email_domain or not fest.firebase_project_id:
            raise ApiError("INTERNAL_ERROR")
        try:
            session = auth.sign_in_with_google(
                state.connection,
                id_token=body.id_token,
                allowed_email_domain=fest.allowed_email_domain,
                firebase_project_id=fest.firebase_project_id,
                now=state.now,
                settings=request.app.state.auth_settings,
                verifier=request.app.state.google_token_verifier,
            )
        except auth.AuthError as error:
            raise auth_error(error) from error
        person = auth.authenticate(state.connection, session.token, now=state.now)
        return session_payload(session, person)


@router.post("/auth/dev-login")
def dev_login(
    body: DevLoginBody,
    request: Request,
) -> dict[str, object]:
    """Local-only dev login bypass; default off and refused in production."""
    dev_settings = request.app.state.dev_login_settings
    if (
        request.app.state.production
        or not dev_settings.enabled
        or not dev_settings.secret
    ):
        raise ApiError("FORBIDDEN")
    if _has_forwarding_headers(request) or not _is_loopback_client(request):
        raise ApiError("FORBIDDEN")
    with _request_state(request) as state:
        config = request.app.state.config
        if is_profile_config(config):
            profile = profile_expectation(config)
            if (
                profile is None
                or profile.environment != ENVIRONMENT_TESTING
                or not body.roll_number.strip().lower().startswith("fake-")
            ):
                raise ApiError("FORBIDDEN")
            try:
                check_profile_database(profile, read_identity(state.connection))
            except IdentityError as error:
                raise ApiError("FORBIDDEN") from error
        try:
            session = auth.dev_login(
                state.connection,
                roll_number=body.roll_number,
                secret=body.secret,
                expected_secret=dev_settings.secret,
                now=state.now,
                settings=request.app.state.auth_settings,
            )
        except auth.AuthError as error:
            raise auth_error(error) from error
        person = auth.authenticate(state.connection, session.token, now=state.now)
        return session_payload(session, person)


@router.post("/auth/logout", status_code=204)
def logout(
    request: Request,
    person: PersonDep,
) -> Response:
    """Revoke the presented session; a second logout is not an error."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "AUTH_LOGOUT")
        auth.revoke_session(
            state.connection, bearer_token(request), now=state.now
        )
    return Response(status_code=204)


def _discord_oauth_error(error: discord_oauth.DiscordOAuthError) -> ApiError:
    if error.reason in {
        discord_oauth.REASON_ALREADY_LINKED,
        discord_oauth.REASON_DISCORD_TAKEN,
    }:
        return ApiError("CONFLICT")
    if error.reason == discord_oauth.REASON_NOT_GUILD_MEMBER:
        return ApiError("FORBIDDEN")
    if error.reason == discord_oauth.REASON_NOT_CONFIGURED:
        return ApiError("INTERNAL_ERROR")
    return ApiError("INVALID_REQUEST")


@router.get("/auth/discord/start")
def discord_oauth_start(
    request: Request,
    person: PersonDep,
) -> dict[str, str]:
    """Start optional Discord OAuth2 linking (single-use 10-min state)."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "DISCORD_OAUTH_START")
        fest = request.app.state.fest_settings
        if not fest.public_base_url:
            raise ApiError("INTERNAL_ERROR")
        try:
            result = discord_oauth.start_link(
                state.connection,
                person_id=person.person_id,
                public_base_url=fest.public_base_url,
                settings=request.app.state.discord_integration_settings,
                now=state.now,
            )
        except discord_oauth.DiscordOAuthError as error:
            raise _discord_oauth_error(error) from error
    return {
        "authorize_url": result.authorize_url,
        "expires_at": result.expires_at,
    }


@router.get("/auth/discord/callback", response_class=HTMLResponse)
def discord_oauth_callback(
    request: Request,
    code: str = Query(min_length=1, max_length=512),
    state_token: str = Query(alias="state", min_length=1, max_length=512),
) -> HTMLResponse:
    """Discord OAuth2 callback returning an explicit confirmation page."""
    with _request_state(request) as state:
        fest = request.app.state.fest_settings
        if not fest.public_base_url:
            raise ApiError("INTERNAL_ERROR")
        try:
            conf = discord_oauth.handle_callback(
                state.connection,
                state=state_token,
                code=code,
                public_base_url=fest.public_base_url,
                settings=request.app.state.discord_integration_settings,
                now=state.now,
                client=request.app.state.discord_oauth_client,
            )
        except discord_oauth.DiscordOAuthError as error:
            raise _discord_oauth_error(error) from error
    safe_name = html.escape(conf.asec_name)
    safe_roll = html.escape(conf.roll_number)
    safe_token = html.escape(conf.confirm_token)
    page = (
        "<!doctype html><html><head><meta charset='utf-8'>"
        "<title>Confirm Discord Link</title></head><body>"
        "<h1>Confirm Discord Link</h1>"
        f"<p>Link this Discord account to <strong>{safe_name}</strong>"
        f" (roll number: <code>{safe_roll}</code>)?</p>"
        "<form method='post' action='/auth/discord/confirm'>"
        f"<input type='hidden' name='confirm_token' value='{safe_token}'/>"
        "<button type='submit'>Confirm link</button>"
        "</form></body></html>"
    )
    return HTMLResponse(content=page, status_code=200)


@router.post("/auth/discord/confirm", response_class=HTMLResponse)
def discord_oauth_confirm(
    request: Request,
) -> HTMLResponse:
    """Finalize Discord linking after explicit confirmation."""
    raw = _raw_body(request)
    confirm_token = ""
    content_type = request.headers.get("content-type", "")
    if "application/json" in content_type:
        try:
            data = json.loads(raw.decode("utf-8"))
            if isinstance(data, dict) and isinstance(data.get("confirm_token"), str):
                confirm_token = data["confirm_token"]
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ApiError("INVALID_REQUEST") from error
    else:
        parsed = parse_qs(raw.decode("utf-8", errors="replace"))
        values = parsed.get("confirm_token")
        if values:
            confirm_token = values[0]
    if not confirm_token or len(confirm_token) > 512:
        raise ApiError("INVALID_REQUEST")
    with _request_state(request) as state:
        try:
            discord_oauth.confirm_link(
                state.connection,
                confirm_token=confirm_token,
                now=state.now,
            )
        except discord_oauth.DiscordOAuthError as error:
            raise _discord_oauth_error(error) from error
    page = (
        "<!doctype html><html><head><meta charset='utf-8'>"
        "<title>Discord Linked</title></head><body>"
        "<h1>Discord account linked</h1>"
        "<p>You can return to the ASEC app now.</p>"
        "</body></html>"
    )
    return HTMLResponse(content=page, status_code=200)


@router.post("/discord/interactions")
def discord_interactions_endpoint(
    request: Request,
) -> dict[str, Any]:
    """OD-F-6 / EIR-06: verified Discord /task slash-command interactions endpoint."""
    settings = request.app.state.discord_integration_settings
    if not settings.public_key:
        raise ApiError("INTERNAL_ERROR")
    signature = request.headers.get("x-signature-ed25519", "")
    timestamp = request.headers.get("x-signature-timestamp", "")
    raw_body = _raw_body(request)
    if not signature or not timestamp or not discord_interactions.verify_discord_signature(
        public_key_hex=settings.public_key,
        signature_hex=signature,
        timestamp=timestamp,
        body=raw_body,
    ):
        raise ApiError("UNAUTHENTICATED")
    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ApiError("INVALID_REQUEST") from error
    if not isinstance(payload, dict):
        raise ApiError("INVALID_REQUEST")
    with _request_state(request) as state:
        return discord_interactions.handle_interaction(
            state.connection,
            payload=payload,
            configured_guild_id=settings.guild_id,
            now=state.now,
        )


@router.get("/me")
def me(
    request: Request,
    person: PersonDep,
) -> dict[str, object]:
    """The caller's own identity, with their own contact details (NFR-SEC-03)."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "ME")
        record = visibility.person_record(state.connection, person.person_id)
        fields = visibility.visible_fields(
            state.connection, person, person.person_id
        )
    if record is None:  # pragma: no cover - authenticate read the same row
        raise ApiError("UNAUTHENTICATED")
    payload = self_person_payload(record, fields)
    festival_name = request.app.state.fest_settings.fest_name
    if festival_name is not None:
        payload["festival_name"] = festival_name
    return {"person": payload}


@router.post("/me/phone")
def update_my_phone(
    body: PhoneUpdateBody,
    request: Request,
    person: PersonDep,
) -> dict[str, str]:
    """FR-ROS-08: save caller's phone (default +91), unique among active people."""
    from backend.roster import normalize_phone_e164

    raw = normalize_phone_e164(body.phone)
    digits = raw[1:]
    if not digits.isdigit() or not (7 <= len(digits) <= 15):
        raise ApiError("INVALID_REQUEST")
    with _request_state(request) as state:
        _authorize(state.connection, person, "ME_PHONE_UPDATE")
        with transaction(state.connection):
            collision = state.connection.execute(
                "SELECT id FROM person"
                " WHERE active = 1 AND phone = ? AND id != ?",
                (raw, person.person_id),
            ).fetchone()
            if collision is not None:
                raise ApiError("CONFLICT")
            state.connection.execute(
                "UPDATE person SET phone = ? WHERE id = ?",
                (raw, person.person_id),
            )
    return {"phone": raw}


@router.get("/me/manager")
def me_manager(
    request: Request,
    person: PersonDep,
) -> dict[str, object]:
    """One direct-manager entry per vertical the caller belongs to (OD-F-1).

    Exception (d) of NFR-SEC-03 lets each entry carry that vertical manager's
    contact details; deactivated managers are returned as ``null``.
    """
    entries: list[dict[str, object]] = []
    with _request_state(request) as state:
        _authorize(state.connection, person, "ME_MANAGER")
        for edge in visibility.direct_managers(state.connection, person.person_id):
            manager_payload: dict[str, object] | None = None
            if edge.manager_person_id is not None:
                row = state.connection.execute(
                    "SELECT active FROM person WHERE id = ?",
                    (edge.manager_person_id,),
                ).fetchone()
                if row is not None and int(row["active"]) == 1:
                    manager = visibility.person_record(
                        state.connection, edge.manager_person_id
                    )
                    if manager is not None:
                        fields = visibility.visible_fields(
                            state.connection, person, edge.manager_person_id
                        )
                        manager_payload = visible_person_payload(manager, fields)
            entries.append(
                {
                    "vertical_id": edge.vertical_id,
                    "vertical_name": edge.vertical_name,
                    "manager": manager_payload,
                }
            )
    return {"managers": entries}


@router.get("/privacy-notice")
def get_privacy_notice(request: Request) -> PrivacyNoticeResponse:
    """Return the configured exact notice text; this endpoint is public."""
    notice = request.app.state.privacy_notice
    if notice is None:
        raise ApiError("NOT_FOUND")
    return PrivacyNoticeResponse(version=notice.version, text=notice.text)


@router.get("/me/consent")
def me_consent(
    request: Request,
    person: PersonDep,
) -> ConsentStatusResponse:
    """Read only the authenticated person's latest consent record."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "ME_CONSENT_READ")
        record = privacy.latest_consent(
            state.connection,
            person_id=person.person_id,
            festival_id=request.app.state.festival_id,
        )
    return ConsentStatusResponse(
        **privacy.consent_status_payload(request.app.state.privacy_notice, record)
    )


@router.post(
    "/me/consent",
    status_code=201,
    responses={
        200: {
            "model": ConsentRecordResponse,
            "description": "Existing consent record",
        }
    },
)
def accept_me_consent(
    body: ConsentRequestBody,
    request: Request,
    person: PersonDep,
    response: Response,
) -> ConsentRecordResponse:
    """Append the caller's consent to the current exact notice version."""
    notice = request.app.state.privacy_notice
    if notice is None:
        raise ApiError("NOT_FOUND")
    with _request_state(request) as state:
        _authorize(state.connection, person, "ME_CONSENT_ACCEPT")
        try:
            record, created = privacy.accept_notice(
                state.connection,
                person_id=person.person_id,
                notice=notice,
                notice_version=body.notice_version,
                accepted_at=state.now,
                festival_id=request.app.state.festival_id,
            )
        except privacy.StaleNoticeVersionError as error:
            raise ApiError("CONFLICT") from error
    response.status_code = 201 if created else 200
    return ConsentRecordResponse(**privacy.consent_record_payload(record))


@router.get("/verticals")
def list_verticals(
    request: Request,
    person: PersonDep,
) -> dict[str, object]:
    """Read-only picker data: vertical ids and names only (all roles)."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "VERTICAL_LIST")
        rows = state.connection.execute(
            "SELECT id, name FROM vertical ORDER BY id"
        ).fetchall()
    return {
        "verticals": [
            {"id": int(row["id"]), "name": str(row["name"])} for row in rows
        ]
    }


@router.get("/verticals/{vertical_id}/ahs")
def vertical_ah_list(
    vertical_id: int,
    request: Request,
    person: PersonDep,
) -> dict[str, object]:
    """CR1/CR2: active AH id/name selection for one vertical (no contacts)."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "VERTICAL_AH_LIST", vertical_id)
        exists = state.connection.execute(
            "SELECT 1 FROM vertical WHERE id = ?", (vertical_id,)
        ).fetchone()
        if exists is None:
            raise ApiError("NOT_FOUND")
        rows = state.connection.execute(
            "SELECT DISTINCT p.id, p.name FROM person AS p"
            " JOIN person_vertical AS pv ON pv.person_id = p.id"
            " WHERE pv.vertical_id = ? AND p.active = 1"
            " AND lower(trim(p.role)) = 'ah' ORDER BY p.id",
            (vertical_id,),
        ).fetchall()
    return {
        "ahs": [
            {"person_id": int(row["id"]), "name": str(row["name"])} for row in rows
        ]
    }


@router.get("/verticals/{vertical_id}/heads")
def vertical_head_list(
    vertical_id: int,
    request: Request,
    person: PersonDep,
) -> dict[str, object]:
    """Active Head id/name selection for one vertical (no contacts)."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "VERTICAL_HEAD_LIST", vertical_id)
        exists = state.connection.execute(
            "SELECT 1 FROM vertical WHERE id = ?", (vertical_id,)
        ).fetchone()
        if exists is None:
            raise ApiError("NOT_FOUND")
        rows = state.connection.execute(
            "SELECT DISTINCT p.id, p.name FROM person AS p"
            " JOIN person_vertical AS pv ON pv.person_id = p.id"
            " WHERE pv.vertical_id = ? AND p.active = 1"
            " AND lower(trim(p.role)) = 'head' ORDER BY p.id",
            (vertical_id,),
        ).fetchall()
    return {
        "heads": [
            {"person_id": int(row["id"]), "name": str(row["name"])} for row in rows
        ]
    }


@router.get("/verticals/{vertical_id}/members")
def vertical_member_list(
    vertical_id: int,
    request: Request,
    person: PersonDep,
) -> dict[str, object]:
    """FCO picker: active Heads, AHs and volunteers in one vertical."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "VERTICAL_MEMBER_LIST", vertical_id)
        exists = state.connection.execute(
            "SELECT 1 FROM vertical WHERE id = ?", (vertical_id,)
        ).fetchone()
        if exists is None:
            raise ApiError("NOT_FOUND")
        rows = state.connection.execute(
            "SELECT DISTINCT p.id, p.name, p.role, p.roll_number FROM person AS p"
            " JOIN person_vertical AS pv ON pv.person_id = p.id"
            " WHERE pv.vertical_id = ? AND p.active = 1"
            " AND lower(trim(p.role)) IN ('head', 'ah', 'volunteer')"
            " ORDER BY p.role, p.name, p.id",
            (vertical_id,),
        ).fetchall()
    return {
        "vertical_id": vertical_id,
        "members": [
            {
                "person_id": int(row["id"]),
                "name": str(row["name"]),
                "role": str(row["role"]),
                "roll_number": str(row["roll_number"]),
            }
            for row in rows
        ],
    }


@router.get("/verticals/{vertical_id}/volunteers")
def vertical_volunteer_list(
    vertical_id: int,
    request: Request,
    person: PersonDep,
) -> dict[str, object]:
    """FC/FCO directory: active volunteers and phone numbers in one vertical."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "VERTICAL_VOLUNTEER_LIST", vertical_id)
        exists = state.connection.execute(
            "SELECT 1 FROM vertical WHERE id = ?", (vertical_id,)
        ).fetchone()
        if exists is None:
            raise ApiError("NOT_FOUND")
        rows = state.connection.execute(
            "SELECT DISTINCT p.id, p.name, p.phone FROM person AS p"
            " JOIN person_vertical AS pv ON pv.person_id = p.id"
            " WHERE pv.vertical_id = ? AND p.active = 1"
            " AND lower(trim(p.role)) = 'volunteer'"
            " ORDER BY p.name, p.id",
            (vertical_id,),
        ).fetchall()
    return {
        "vertical_id": vertical_id,
        "volunteers": [
            {
                "person_id": int(row["id"]),
                "name": str(row["name"]),
                "phone": None if row["phone"] is None else str(row["phone"]),
            }
            for row in rows
        ],
    }


@router.get("/festival/overview")
def festival_overview(
    request: Request,
    person: PersonDep,
) -> dict[str, object]:
    """FC/FCO high-level vertical and aggregate task progress view."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "FESTIVAL_OVERVIEW")
        view = dashboards.festival_overview(state.connection)
    return festival_overview_payload(view)


@router.get("/festival/heads")
def festival_heads_directory(
    request: Request,
    person: PersonDep,
) -> dict[str, object]:
    """FC/FCO organization-wide directory of active Heads and phone contacts."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "FESTIVAL_HEADS_DIRECTORY")
        view = dashboards.festival_heads_directory(state.connection)
    return festival_heads_directory_payload(view)


@router.get("/verticals/{vertical_id}/ah-contacts")
def fco_ah_contacts(
    vertical_id: int,
    request: Request,
    person: PersonDep,
) -> dict[str, object]:
    """Audited active AH name/phone lookup for one selected vertical."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "AH_CONTACT_LOOKUP")
        contacts = read_models.fco_ah_contacts(
            state.connection,
            actor_person_id=person.person_id,
            actor_role=person.role,
            vertical_id=vertical_id,
            looked_up_at=state.now,
        )
        if contacts is None:
            raise ApiError("NOT_FOUND")
    return ah_contacts_payload(vertical_id, contacts)


@router.get("/coordination/tracking")
def coordination_tracking(
    request: Request,
    person: PersonDep,
) -> dict[str, object]:
    """FCO-only pending/decided requests and outstanding cross-vertical work."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "COORDINATION_TRACKING")
        view = coordination.get_tracking(
            state.connection,
            actor_person_id=person.person_id,
            now=state.now,
            stale_after_seconds=(
                request.app.state.fco_settings.pending_stale_seconds
            ),
        )
    return coordination_tracking_payload(view)


@router.get("/coordination/tasks/{task_id}")
def get_coordination_task_detail(
    task_id: int,
    request: Request,
    person: PersonDep,
) -> Response:
    """FCO-only read-only cross-vertical task detail without volunteer details."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "COORDINATION_TASK_READ", task_id)
        status, payload = _execute(
            lambda: (
                200,
                {
                    "task": coordination_task_detail_payload(
                        coordination.get_task_detail(
                            state.connection,
                            task_id,
                            actor_person_id=person.person_id,
                            now=state.now,
                            stale_after_seconds=(
                                request.app.state.fco_settings.pending_stale_seconds
                            ),
                        )
                    )
                },
            )
        )
    return _json_response(payload, status)


@router.post("/coordination/nudges")
def send_coordination_nudge(
    body: NudgeBody,
    request: Request,
    person: PersonDep,
) -> Response:
    """Send one explicit in-app nudge to an eligible item's current targets."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "COORDINATION_NUDGE", body.item_id)

        def work() -> tuple[int, dict[str, Any]]:
            result = coordination.send_nudge(
                state.connection,
                actor_person_id=person.person_id,
                item_type=body.item_type,
                item_id=body.item_id,
                now=state.now,
                cooldown_seconds=(
                    request.app.state.fco_settings.nudge_cooldown_seconds
                ),
            )
            return 200, nudge_payload(result)

        return _run_mutation(
            request, state, person, "COORDINATION_NUDGE", work
        )


@router.post("/coordination/escalations", status_code=201)
def raise_coordination_escalation(
    body: FestivalEscalationRaiseBody,
    request: Request,
    person: PersonDep,
) -> Response:
    """An involved Head/AH escalates eligible cross-vertical work to FCO."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "COORDINATION_ESCALATION_RAISE")

        def work() -> tuple[int, dict[str, Any]]:
            escalation, notified = festival_escalations.raise_escalation(
                state.connection,
                actor_person_id=person.person_id,
                item_type=body.item_type,
                item_id=body.item_id,
                title=body.title,
                description=body.description,
                now=state.now,
            )
            return 201, {"escalation": escalation, "notified": notified}

        return _run_mutation(
            request, state, person, "COORDINATION_ESCALATION_RAISE", work
        )


@router.get("/coordination/escalations")
def list_coordination_escalations(
    request: Request,
    person: PersonDep,
) -> Response:
    """The FCO inbox with task details, reason and relevant history."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "COORDINATION_ESCALATION_LIST")
        status, payload = _execute(
            lambda: (
                200,
                {
                    "escalations": list(
                        festival_escalations.fco_inbox(
                            state.connection, actor_person_id=person.person_id
                        )
                    )
                },
            )
        )
    return _json_response(payload, status)


@router.get("/coordination/escalations/{escalation_id}")
def get_coordination_escalation(
    escalation_id: int,
    request: Request,
    person: PersonDep,
) -> Response:
    """FCO sees full detail; the raiser sees status only."""
    with _request_state(request) as state:
        _authorize(
            state.connection,
            person,
            "COORDINATION_ESCALATION_READ",
            escalation_id,
        )
        status, payload = _execute(
            lambda: (
                200,
                {
                    "escalation": festival_escalations.read_escalation(
                        state.connection,
                        escalation_id,
                        actor_person_id=person.person_id,
                    )
                },
            )
        )
    return _json_response(payload, status)


@router.post("/coordination/escalations/{escalation_id}/status")
def update_coordination_escalation_status(
    escalation_id: int,
    body: FestivalEscalationStatusBody,
    request: Request,
    person: PersonDep,
) -> Response:
    """An FCO advances the lifecycle by one state and is audited as actor."""
    with _request_state(request) as state:
        _authorize(
            state.connection, person, "COORDINATION_ESCALATION_STATUS", escalation_id
        )

        def work() -> tuple[int, dict[str, Any]]:
            festival_escalations.advance_escalation(
                state.connection,
                escalation_id,
                actor_person_id=person.person_id,
                new_status=body.status,
                now=state.now,
                note=body.note,
            )
            escalation = festival_escalations.read_escalation(
                state.connection,
                escalation_id,
                actor_person_id=person.person_id,
            )
            return 200, {"escalation": escalation}

        return _run_mutation(
            request, state, person, "COORDINATION_ESCALATION_STATUS", work
        )


@router.post("/coordination/escalations/{escalation_id}/actions", status_code=201)
def add_coordination_escalation_action(
    escalation_id: int,
    body: FestivalEscalationActionBody,
    request: Request,
    person: PersonDep,
) -> Response:
    """An FCO appends a coordination action with actor and time."""
    with _request_state(request) as state:
        _authorize(
            state.connection, person, "COORDINATION_ESCALATION_ACTION", escalation_id
        )

        def work() -> tuple[int, dict[str, Any]]:
            festival_escalations.record_coordination_action(
                state.connection,
                escalation_id,
                actor_person_id=person.person_id,
                details=body.details,
                now=state.now,
            )
            escalation = festival_escalations.read_escalation(
                state.connection,
                escalation_id,
                actor_person_id=person.person_id,
            )
            return 201, {"escalation": escalation}

        return _run_mutation(
            request, state, person, "COORDINATION_ESCALATION_ACTION", work
        )


# ---------------------------------------------------------------------------
# Festival-level FC assignments (S2c; SPEC §§4.6, 5.8)
# ---------------------------------------------------------------------------


@router.get("/festival-tasks/assignees")
def list_festival_task_assignees(
    request: Request,
    person: PersonDep,
) -> dict[str, object]:
    """FC-only read of active Head/FCO identities without contact fields."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "FESTIVAL_TASK_ASSIGNEES")
        assignees = festival_tasks.list_assignable_people(
            state.connection, actor_person_id=person.person_id
        )
    return {"assignees": assignees}


@router.post("/festival-tasks", status_code=201)
def create_festival_task(
    body: FestivalTaskCreateBody,
    request: Request,
    person: PersonDep,
) -> Response:
    """FC assigns one festival-level task to an active Head or FCO."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "FESTIVAL_TASK_CREATE")

        def work() -> tuple[int, dict[str, Any]]:
            view = festival_tasks.create_festival_task(
                state.connection,
                actor_person_id=person.person_id,
                assignee_person_id=body.assignee_person_id,
                description=body.description,
                now=state.now,
            )
            return 201, {"festival_task": festival_task_payload(view)}

        return _run_mutation(request, state, person, "FESTIVAL_TASK_CREATE", work)


@router.get("/festival-tasks/assigned-by-me")
def list_festival_tasks_assigned_by_me(
    request: Request,
    person: PersonDep,
) -> dict[str, object]:
    """FC sees only festival tasks they assigned."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "FESTIVAL_TASK_LIST_ASSIGNED_BY")
        views = festival_tasks.list_assigned_by(
            state.connection, actor_person_id=person.person_id
        )
    return festival_task_list_payload(views)


@router.get("/festival-tasks/assigned-to-me")
def list_festival_tasks_assigned_to_me(
    request: Request,
    person: PersonDep,
) -> dict[str, object]:
    """Head/FCO sees only received festival tasks, including cancelled ones."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "FESTIVAL_TASK_LIST_ASSIGNED_TO")
        views = festival_tasks.list_assigned_to(
            state.connection, actor_person_id=person.person_id
        )
    return festival_task_list_payload(views)


@router.post("/festival-tasks/{task_id}/status")
def update_festival_task_status(
    task_id: int,
    body: FestivalTaskStatusBody,
    request: Request,
    person: PersonDep,
) -> Response:
    """Head/FCO assignee advances their own festival task status."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "FESTIVAL_TASK_STATUS", task_id)

        def work() -> tuple[int, dict[str, Any]]:
            view = festival_tasks.update_festival_task_status(
                state.connection,
                task_id,
                actor_person_id=person.person_id,
                status=body.status,
                now=state.now,
            )
            return 200, {"festival_task": festival_task_payload(view)}

        return _run_mutation(request, state, person, "FESTIVAL_TASK_STATUS", work)


@router.post("/festival-tasks/{task_id}/cancel")
def cancel_festival_task(
    task_id: int,
    body: FestivalTaskCancelBody,
    request: Request,
    person: PersonDep,
) -> Response:
    """The assigning FC cancels their unfinished festival task."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "FESTIVAL_TASK_CANCEL", task_id)

        def work() -> tuple[int, dict[str, Any]]:
            view = festival_tasks.cancel_festival_task(
                state.connection,
                task_id,
                actor_person_id=person.person_id,
                reason=body.reason,
                now=state.now,
            )
            return 200, {"festival_task": festival_task_payload(view)}

        return _run_mutation(request, state, person, "FESTIVAL_TASK_CANCEL", work)


@router.post("/festival-announcements", status_code=201)
def publish_festival_announcement(
    body: FestivalAnnouncementBody,
    request: Request,
    person: PersonDep,
) -> Response:
    """FC/FCO publishes to one/multiple selected verticals or all snapshot IDs."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "FESTIVAL_ANNOUNCEMENT_PUBLISH")

        def work() -> tuple[int, dict[str, Any]]:
            view, notification_count = festival_announcements.publish(
                state.connection,
                actor_person_id=person.person_id,
                content=body.content,
                vertical_ids=None if body.vertical_ids is None else tuple(body.vertical_ids),
                all_verticals=body.all_verticals,
                now=state.now,
            )
            return 201, {
                "announcement": festival_announcement_payload(view),
                "notification_count": notification_count,
            }

        return _run_mutation(
            request, state, person, "FESTIVAL_ANNOUNCEMENT_PUBLISH", work
        )


@router.get("/festival-announcements/feed")
def festival_announcement_feed(
    request: Request,
    person: PersonDep,
) -> dict[str, object]:
    """Feed of direct festival announcements matching current membership."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "FESTIVAL_ANNOUNCEMENT_FEED")
        views = festival_announcements.audience_feed(
            state.connection, actor_person_id=person.person_id
        )
    return {"announcements": [festival_announcement_payload(item) for item in views]}


@router.get("/festival-announcements/sent")
def festival_announcements_sent(
    request: Request,
    person: PersonDep,
) -> dict[str, object]:
    """Private sent view for the requesting FC/FCO."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "FESTIVAL_ANNOUNCEMENT_SENT")
        views = festival_announcements.sent_by(
            state.connection, actor_person_id=person.person_id
        )
    return {"announcements": [festival_announcement_payload(item) for item in views]}


# ---------------------------------------------------------------------------
# Tasks (FR-TSK-*)
# ---------------------------------------------------------------------------


@router.post("/tasks", status_code=201)
def create_task(
    body: CreateTaskBody,
    request: Request,
    person: PersonDep,
) -> Response:
    """Create a task directly; the same writer and notifications as accept."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "TASK_CREATE")

        def work() -> tuple[int, dict[str, Any]]:
            result = review.create_task(
                state.connection,
                actor_person_id=person.person_id,
                source_vertical_id=body.source_vertical_id,
                task_type=body.task_type,
                assignment_mode=body.assignment_mode,
                description=body.description,
                assignee_person_ids=tuple(body.assignee_person_ids),
                people_needed=body.people_needed,
                people_needed_unlimited=body.people_needed_unlimited,
                responsible_vertical_id=body.responsible_vertical_id,
                affected_vertical_ids=tuple(body.affected_vertical_ids),
                attributes=tuple(sorted(body.attributes.items())),
                request_message=body.request_message,
            )
            summary = task_service.get_created_task_summary(
                state.connection,
                result.task_id,
                creator_person_id=person.person_id,
            )
            return 201, {
                "task": task_payload(summary),
                "approval_state": result.approval_state,
            }

        return _run_mutation(request, state, person, "TASK_CREATE", work)


@router.get("/tasks")
def list_tasks(
    request: Request,
    person: PersonDep,
    limit: int | None = Query(default=None),
    offset: int = Query(default=0),
    scope: Literal["assigned", "created", "delegated"] | None = None,
) -> dict[str, object]:
    """Visible tasks only, in a client-bounded page (FR-UI-02)."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "TASK_LIST")
        read = request.app.state.read_settings
        page_limit = read.tasks_page_default if limit is None else limit
        if page_limit < 1 or page_limit > read.tasks_page_max or offset < 0:
            raise ApiError("INVALID_REQUEST")
        visible = task_service.visible_tasks(
            state.connection, viewer_person_id=person.person_id, scope=scope
        )
    page = visible[offset : offset + page_limit]
    return {
        "tasks": [task_payload(task) for task in page],
        "limit": page_limit,
        "offset": offset,
    }


@router.get("/tasks/{task_id}")
def get_task(
    task_id: int,
    request: Request,
    person: PersonDep,
    scope: Literal["created", "assigned", "delegated"] | None = None,
) -> Response:
    """One visible task; hidden or cancelled rows are 404 (FR-TSK-11)."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "TASK_VIEW", task_id)

        def read() -> tuple[int, dict[str, object]]:
            if scope == "created":
                task = task_service.get_created_task_summary(
                    state.connection, task_id, creator_person_id=person.person_id
                )
                progress = dashboards.task_progress_view(
                    state.connection, person, task, include_created=True
                )
                return 200, task_progress_payload(progress)
            task = task_service.get_task_summary(
                state.connection, task_id, viewer_person_id=person.person_id,
                include_cancelled=scope is not None,
            )
            return 200, {"task": task_payload(task)}

        status, payload = _execute(read)
    return _json_response(payload, status)


@router.post("/tasks/{task_id}/claims", status_code=201)
def claim_task(
    task_id: int,
    request: Request,
    person: PersonDep,
) -> Response:
    """Claim one place on an OPEN task (FR-TSK-04, AC-08)."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "TASK_CLAIM", task_id)

        def work() -> tuple[int, dict[str, Any]]:
            assignment_id = task_service.claim_open_task(
                state.connection, task_id, person.person_id
            )
            return 201, {"task_id": task_id, "assignment_id": assignment_id}

        return _run_mutation(request, state, person, "TASK_CLAIM", work)


@router.post("/tasks/{task_id}/agreement")
def set_agreement(
    task_id: int,
    body: AgreementBody,
    request: Request,
    person: PersonDep,
) -> Response:
    """Accept or deny one assignment (FR-TSK-03/05)."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "TASK_AGREEMENT", task_id)
        assignee = (
            person.person_id
            if body.assignee_person_id is None
            else body.assignee_person_id
        )

        def work() -> tuple[int, dict[str, Any]]:
            task_service.set_agreement(
                state.connection,
                task_id,
                person.person_id,
                assignee,
                body.agreement,
            )
            return 200, {"task_id": task_id, "agreement": body.agreement}

        return _run_mutation(request, state, person, "TASK_AGREEMENT", work)


@router.post("/tasks/{task_id}/status")
def update_status(
    task_id: int,
    body: StatusBody,
    request: Request,
    person: PersonDep,
) -> Response:
    """Advance one accepted assignee's work status (FR-TSK-06/07)."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "TASK_STATUS", task_id)

        def work() -> tuple[int, dict[str, Any]]:
            task_service.update_work_status(
                state.connection,
                task_id,
                person.person_id,
                body.status,
                assignee_person_id=body.assignee_person_id,
            )
            return 200, {"task_id": task_id, "work_status": body.status}

        return _run_mutation(request, state, person, "TASK_STATUS", work)


@router.patch("/tasks/{task_id}")
def edit_task(
    task_id: int,
    body: TaskEditBody,
    request: Request,
    person: PersonDep,
) -> Response:
    """Edit a task with an expected version (FR-TSK-12/16, AC-19)."""
    supplied: dict[str, object] = {}
    for name in ("description", "people_needed", "attributes"):
        if name in body.model_fields_set:
            value = getattr(body, name)
            if name == "attributes" and value is not None:
                value = tuple(sorted(value.items()))
            supplied[name] = value
    changes = TaskEdit(**supplied)
    with _request_state(request) as state:
        _authorize(state.connection, person, "TASK_EDIT", task_id)

        def work() -> tuple[int, dict[str, Any]]:
            task_service.edit_task(
                state.connection,
                task_id,
                person.person_id,
                body.expected_version,
                changes,
            )
            summary = task_service.get_task_summary(
                state.connection, task_id, viewer_person_id=person.person_id
            )
            return 200, {"task": task_payload(summary)}

        return _run_mutation(request, state, person, "TASK_EDIT", work)


@router.post("/tasks/{task_id}/reassign")
def reassign_task(
    task_id: int,
    body: ReassignBody,
    request: Request,
    person: PersonDep,
) -> Response:
    """Add and/or remove assignees (FR-TSK-10/16)."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "TASK_REASSIGN", task_id)

        def work() -> tuple[int, dict[str, Any]]:
            task_service.reassign_task(
                state.connection,
                task_id,
                person.person_id,
                body.expected_version,
                add=tuple(body.add),
                remove=tuple(body.remove),
            )
            summary = task_service.get_task_summary(
                state.connection, task_id, viewer_person_id=person.person_id
            )
            return 200, {"task": task_payload(summary)}

        return _run_mutation(request, state, person, "TASK_REASSIGN", work)


@router.post("/tasks/{task_id}/cancel")
def cancel_task(
    task_id: int,
    body: CancelBody,
    request: Request,
    person: PersonDep,
) -> Response:
    """Cancel a live task and its unfinished assignments (FR-TSK-08)."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "TASK_CANCEL", task_id)

        def work() -> tuple[int, dict[str, Any]]:
            task_service.cancel_task(
                state.connection, task_id, person.person_id, body.reason
            )
            return 200, {"task_id": task_id, "cancelled": True}

        return _run_mutation(request, state, person, "TASK_CANCEL", work)


@router.post("/tasks/{task_id}/decline")
def decline_task(
    task_id: int,
    body: DeclineBody,
    request: Request,
    person: PersonDep,
) -> Response:
    """Receiving Head declines a Head-created cross-vertical task."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "TASK_DECLINE", task_id)

        def work() -> tuple[int, dict[str, Any]]:
            escalation_id = task_service.decline_head_task(
                state.connection, task_id, person.person_id, body.reason
            )
            return 200, {
                "task_id": task_id,
                "declined": True,
                "escalation_id": escalation_id,
            }

        return _run_mutation(request, state, person, "TASK_DECLINE", work)


@router.get("/tasks/{task_id}/history")
def get_task_history(
    task_id: int,
    request: Request,
    person: PersonDep,
) -> Response:
    """Ordered history for one visible task (owner 2026-12-24)."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "TASK_HISTORY", task_id)
        status, payload = _execute(
            lambda: (
                200,
                {
                    "history": task_history_payload(
                        task_service.task_history(
                            state.connection,
                            task_id,
                            viewer_person_id=person.person_id,
                        )
                    )
                },
            )
        )
    return _json_response(payload, status)


@router.post("/tasks/{task_id}/delegations", status_code=201)
def create_task_delegation(
    task_id: int,
    body: DelegationBody,
    request: Request,
    person: PersonDep,
) -> Response:
    """Delegate one accepted responsibility (or sub-delegation) to recipients."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "TASK_DELEGATE", task_id)

        def work() -> tuple[int, dict[str, Any]]:
            created = task_service.delegate_task(
                state.connection,
                task_id,
                person.person_id,
                tuple(body.recipient_person_ids),
                source_delegation_id=body.source_delegation_id,
                client_request_id=body.client_request_id,
                note=body.note,
            )
            return 201, {"delegations": delegations_payload(created)}

        return _run_mutation(request, state, person, "TASK_DELEGATE", work)


@router.get("/tasks/{task_id}/delegations/candidates")
def list_delegation_candidates(
    task_id: int,
    request: Request,
    person: PersonDep,
    source_delegation_id: int | None = Query(default=None, ge=1),
) -> dict[str, object]:
    with _request_state(request) as state:
        _authorize(state.connection, person, "TASK_DELEGATION_CANDIDATES", task_id)
        _, payload = _execute(lambda: (200, {
            "candidates": task_service.delegation_candidates(
                state.connection, task_id, person.person_id, source_delegation_id
            ),
        }))
        return payload


@router.get("/tasks/{task_id}/delegations")
def list_task_delegations_endpoint(
    task_id: int,
    request: Request,
    person: PersonDep,
) -> Response:
    """Delegation lineage for one visible task."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "TASK_DELEGATION_LIST", task_id)
        status, payload = _execute(
            lambda: (
                200,
                {
                    "delegations": delegations_payload(
                        task_service.list_task_delegations(
                            state.connection,
                            task_id,
                            viewer_person_id=person.person_id,
                        )
                    )
                },
            )
        )
    return _json_response(payload, status)


@router.get("/delegations")
def list_my_delegations_endpoint(
    request: Request,
    person: PersonDep,
    include_resolved: bool = Query(default=True),
) -> Response:
    """Delegations the caller participates in, as delegator, delegatee or ancestor."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "MY_DELEGATION_LIST")
        status, payload = _execute(
            lambda: (
                200,
                {
                    "delegations": delegations_payload(
                        task_service.list_my_delegations(
                            state.connection,
                            viewer_person_id=person.person_id,
                            include_resolved=include_resolved,
                        )
                    )
                },
            )
        )
    return _json_response(payload, status)


@router.get("/delegations/{delegation_id}")
def get_delegation_endpoint(
    delegation_id: int,
    request: Request,
    person: PersonDep,
) -> Response:
    """One delegation visible to a task participant."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "DELEGATION_VIEW", delegation_id)
        status, payload = _execute(
            lambda: (
                200,
                {
                    "delegation": delegation_payload(
                        task_service.get_delegation(
                            state.connection,
                            delegation_id,
                            viewer_person_id=person.person_id,
                        )
                    )
                },
            )
        )
    return _json_response(payload, status)


@router.post("/delegations/{delegation_id}/agreement")
def set_delegation_agreement_endpoint(
    delegation_id: int,
    body: DelegationAgreementBody,
    request: Request,
    person: PersonDep,
) -> Response:
    """The delegated recipient accepts or denies the delegation."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "DELEGATION_AGREEMENT", delegation_id)

        def work() -> tuple[int, dict[str, Any]]:
            summary = task_service.set_delegation_agreement(
                state.connection,
                delegation_id,
                person.person_id,
                body.agreement,
            )
            return 200, {"delegation": delegation_payload(summary)}

        return _run_mutation(request, state, person, "DELEGATION_AGREEMENT", work)


@router.post("/delegations/{delegation_id}/status")
def update_delegation_status_endpoint(
    delegation_id: int,
    body: DelegationStatusBody,
    request: Request,
    person: PersonDep,
) -> Response:
    """The delegated recipient advances the delegated work status."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "DELEGATION_STATUS", delegation_id)

        def work() -> tuple[int, dict[str, Any]]:
            summary = task_service.update_delegation_status(
                state.connection,
                delegation_id,
                person.person_id,
                body.status,
            )
            return 200, {"delegation": delegation_payload(summary)}

        return _run_mutation(request, state, person, "DELEGATION_STATUS", work)


@router.post("/delegations/{delegation_id}/cancel")
def cancel_delegation_endpoint(
    delegation_id: int,
    body: DelegationCancelBody,
    request: Request,
    person: PersonDep,
) -> Response:
    """Cancel a delegation and its unfinished descendants."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "DELEGATION_CANCEL", delegation_id)

        def work() -> tuple[int, dict[str, Any]]:
            summary = task_service.cancel_delegation(
                state.connection,
                delegation_id,
                person.person_id,
                body.reason,
            )
            return 200, {"delegation": delegation_payload(summary)}

        return _run_mutation(request, state, person, "DELEGATION_CANCEL", work)


@router.post("/delegations/{delegation_id}/reassign")
def reassign_delegation_endpoint(
    delegation_id: int,
    body: DelegationReassignBody,
    request: Request,
    person: PersonDep,
) -> Response:
    """Reassign a delegation to another eligible recipient, preserving lineage."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "DELEGATION_REASSIGN", delegation_id)

        def work() -> tuple[int, dict[str, Any]]:
            summary = task_service.reassign_delegation(
                state.connection,
                delegation_id,
                person.person_id,
                body.recipient_person_id,
                client_request_id=body.client_request_id,
                note=body.note,
            )
            return 200, {"delegation": delegation_payload(summary)}

        return _run_mutation(request, state, person, "DELEGATION_REASSIGN", work)


# ---------------------------------------------------------------------------
# Proposal review (FR-REV-*)
# ---------------------------------------------------------------------------


@router.get("/proposals/{proposal_id}")
def get_proposal(
    proposal_id: int,
    request: Request,
    person: PersonDep,
) -> Response:
    """The Phase 6 reviewer view; the one response carrying message content."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "PROPOSAL_VIEW", proposal_id)
        status, payload = _execute(
            lambda: (
                200,
                proposal_review_payload(
                    review.get_proposal_review(
                        state.connection,
                        proposal_id,
                        actor_person_id=person.person_id,
                        config=request.app.state.config,
                    )
                ),
            )
        )
    return _json_response(payload, status)


def _proposal_edit(body: ProposalEditBody) -> ProposalEdit:
    """Translate the request body into the service's edit value."""
    supplied: dict[str, object] = {}
    for name in body.model_fields_set - {"expected_revision_number"}:
        value = getattr(body, name)
        if name == "assignees" and value is not None:
            value = tuple(
                AssigneeSelection(text=item.text, person_id=item.person_id)
                for item in value
            )
        elif name == "affected_vertical_ids" and value is not None:
            value = tuple(value)
        elif name == "attributes" and value is not None:
            value = tuple(sorted(value.items()))
        supplied[name] = value
    return ProposalEdit(**supplied)


@router.post("/proposals/{proposal_id}/edits")
def edit_proposal(
    proposal_id: int,
    body: ProposalEditBody,
    request: Request,
    person: PersonDep,
) -> Response:
    """Append one immutable revision (FR-REV-03/04)."""
    changes = _proposal_edit(body)
    with _request_state(request) as state:
        _authorize(state.connection, person, "PROPOSAL_EDIT", proposal_id)

        def work() -> tuple[int, dict[str, Any]]:
            result = review.save_proposal_edit(
                state.connection,
                proposal_id,
                actor_person_id=person.person_id,
                expected_revision_number=body.expected_revision_number,
                changes=changes,
                config=request.app.state.config,
            )
            return 200, edit_result_payload(result)

        return _run_mutation(request, state, person, "PROPOSAL_EDIT", work)


@router.post("/proposals/{proposal_id}/accept")
def accept_proposal(
    proposal_id: int,
    body: AcceptBody,
    request: Request,
    person: PersonDep,
) -> Response:
    """Accept a proposal and materialize its entity (FR-REV-05, AC-18)."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "PROPOSAL_ACCEPT", proposal_id)
        _authorize_acceptance(state.connection, person, proposal_id)

        def work() -> tuple[int, dict[str, Any]]:
            result = review.accept_proposal(
                state.connection,
                proposal_id,
                actor_person_id=person.person_id,
                expected_revision_number=body.expected_revision_number,
                note=body.note,
                request_message=body.request_message,
                config=request.app.state.config,
            )
            return 200, accept_result_payload(result)

        return _run_mutation(request, state, person, "PROPOSAL_ACCEPT", work)


@router.post("/proposals/{proposal_id}/reject")
def reject_proposal(
    proposal_id: int,
    body: RejectBody,
    request: Request,
    person: PersonDep,
) -> Response:
    """Reject a proposal, keeping it and its revisions (FR-REV-07)."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "PROPOSAL_REJECT", proposal_id)

        def work() -> tuple[int, dict[str, Any]]:
            result = review.reject_proposal(
                state.connection,
                proposal_id,
                actor_person_id=person.person_id,
                note=body.note,
                config=request.app.state.config,
            )
            return 200, reject_result_payload(result)

        return _run_mutation(request, state, person, "PROPOSAL_REJECT", work)


# ---------------------------------------------------------------------------
# Approvals (FR-XV-04, FR-APR-*)
# ---------------------------------------------------------------------------


@router.get("/approvals")
def list_approvals(
    request: Request,
    person: PersonDep,
) -> Response:
    """Undecided requests visible to the caller (FR-UI-03)."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "APPROVAL_LIST")
        status, payload = _execute(
            lambda: (
                200,
                {
                    "approvals": [
                        approval_payload(
                            view,
                            now=state.now,
                            stale_after_seconds=(
                                request.app.state.fco_settings.pending_stale_seconds
                            ),
                        )
                        for view in approvals.list_pending_approvals(
                            state.connection, actor_person_id=person.person_id
                        )
                    ]
                },
            )
        )
    return _json_response(payload, status)


@router.get("/approvals/{request_id}")
def get_approval(
    request_id: int,
    request: Request,
    person: PersonDep,
) -> Response:
    """One approval request the caller may see."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "APPROVAL_READ", request_id)
        status, payload = _execute(
            lambda: (
                200,
                {
                    "approval": approval_payload(
                        approvals.get_approval_request(
                            state.connection,
                            request_id,
                            actor_person_id=person.person_id,
                        ),
                        now=state.now,
                        stale_after_seconds=(
                            request.app.state.fco_settings.pending_stale_seconds
                        ),
                    )
                },
            )
        )
    return _json_response(payload, status)


@router.post("/approvals/{request_id}/decision")
def decide_approval(
    request_id: int,
    body: DecisionBody,
    request: Request,
    person: PersonDep,
) -> Response:
    """Resolve one request; the first decision wins (FR-XV-04, AC-15)."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "APPROVAL_DECIDE", request_id)

        def work() -> tuple[int, dict[str, Any]]:
            result = approvals.decide_request(
                state.connection,
                request_id,
                actor_person_id=person.person_id,
                decision=body.decision,
                message=body.message,
            )
            return 200, decision_payload(result)

        return _run_mutation(request, state, person, "APPROVAL_DECIDE", work)


@router.post("/approvals/{request_id}/override")
def override_approval(
    request_id: int,
    body: ApprovalOverrideBody,
    request: Request,
    person: PersonDep,
) -> Response:
    """FCO-only audited reopen-and-override of a denied request."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "APPROVAL_OVERRIDE", request_id)

        def work() -> tuple[int, dict[str, Any]]:
            result = approvals.override_denied_request(
                state.connection,
                request_id,
                actor_person_id=person.person_id,
                decision=body.decision,
                message=body.message,
            )
            return 200, decision_payload(result)

        return _run_mutation(request, state, person, "APPROVAL_OVERRIDE", work)


# ---------------------------------------------------------------------------
# Notifications and push endpoints (FR-NOT-07)
# ---------------------------------------------------------------------------


@router.get("/notifications")
def list_notifications(
    request: Request,
    person: PersonDep,
    unread_only: bool = Query(default=False),
) -> dict[str, object]:
    """Only the caller's own notifications, newest last (NFR-SEC-03)."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "NOTIFICATION_LIST")
        views = notification_delivery.list_notifications(
            state.connection,
            person_id=person.person_id,
            unread_only=unread_only,
        )
    return {"notifications": [notification_payload(view) for view in views]}


@router.post("/notifications/{notification_id}/read")
def mark_notification_read(
    notification_id: int,
    request: Request,
    person: PersonDep,
) -> Response:
    """Mark the caller's own notification read; a repeat is not an error."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "NOTIFICATION_READ", notification_id)
        status, payload = _execute(
            lambda: (
                200,
                {
                    "notification_id": notification_id,
                    "read": notification_delivery.mark_read(
                        state.connection,
                        notification_id,
                        person_id=person.person_id,
                        now=state.now,
                    ),
                },
            )
        )
    return _json_response(payload, status)


@router.post("/push-endpoints", status_code=201)
def register_push_endpoint(
    body: PushEndpointBody,
    request: Request,
    person: PersonDep,
) -> Response:
    """Register (or refresh) the caller's own push endpoint."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "PUSH_ENDPOINT_REGISTER")

        def work() -> tuple[int, dict[str, Any]]:
            endpoint_id = notification_delivery.register_endpoint(
                state.connection,
                person_id=person.person_id,
                token=body.token,
                provider=body.provider,
                now=state.now,
            )
            return 201, push_endpoint_payload(endpoint_id, active=True)

        return _run_mutation(request, state, person, "PUSH_ENDPOINT_REGISTER", work)


@router.delete("/push-endpoints/{endpoint_id}")
def deactivate_push_endpoint(
    endpoint_id: int,
    request: Request,
    person: PersonDep,
) -> dict[str, object]:
    """Deactivate the caller's own endpoint; a repeat is not an error."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "PUSH_ENDPOINT_DEACTIVATE", endpoint_id)
        notification_delivery.deactivate_endpoint(
            state.connection, endpoint_id, person_id=person.person_id
        )
    return push_endpoint_payload(endpoint_id, active=False)


# ---------------------------------------------------------------------------
# Dashboards (FR-UI-02..05, NFR-SEC-03, NFR-REL-06)
# ---------------------------------------------------------------------------


@router.get("/dashboard/volunteer")
def volunteer_dashboard(
    request: Request,
    person: PersonDep,
) -> dict[str, object]:
    """FR-UI-02: own tasks, claimable open tasks and own notifications."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "DASHBOARD_VOLUNTEER")
        read = request.app.state.read_settings
        view = dashboards.volunteer_dashboard(
            state.connection, actor=person, limit=read.dashboard_list_limit
        )
    return dashboard_volunteer_payload(view)


@router.get("/dashboard/ah")
def ah_dashboard(
    request: Request,
    person: PersonDep,
) -> dict[str, object]:
    """FR-UI-03: review queue, created tasks, direct reports, approvals."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "DASHBOARD_AH")
        read = request.app.state.read_settings
        view = dashboards.ah_dashboard(
            state.connection, actor=person, limit=read.dashboard_list_limit
        )
    return dashboard_ah_payload(view)


@router.get("/dashboard/head")
def head_dashboard(
    request: Request,
    person: PersonDep,
) -> dict[str, object]:
    """FR-UI-04: the vertical's tasks and people, plus affected cross-vertical work."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "DASHBOARD_HEAD")
        read = request.app.state.read_settings
        view = dashboards.head_dashboard(
            state.connection, actor=person, limit=read.dashboard_list_limit
        )
    return dashboard_head_payload(view)


@router.get("/team")
def team_overview(
    request: Request,
    person: PersonDep,
    vertical_id: int | None = Query(default=None, ge=1),
) -> dict[str, object]:
    """FR-UI-03/04: the caller's own level of the read-only team hierarchy."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "TEAM_READ")
        _status, payload = _execute(
            lambda: (
                200,
                team_payload(
                    team.team_overview(
                        state.connection, actor_person_id=person.person_id, vertical_id=vertical_id
                    )
                ),
            )
        )
    return payload


@router.post("/team/volunteers", status_code=201)
def add_team_volunteer(
    body: AddVolunteerBody,
    request: Request,
    person: PersonDep,
) -> Response:
    """FR-ROS-04: AH adds a volunteer (name and roll number only) to own vertical."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "VOLUNTEER_ADD")

        def work() -> tuple[int, dict[str, Any]]:
            result = volunteer_roster.add_volunteer(
                state.connection,
                actor_person_id=person.person_id,
                vertical_id=body.vertical_id,
                name=body.name,
                roll_number=body.roll_number,
                now=state.now,
            )
            return 201, {
                "person_id": result.person_id,
                "name": result.name,
                "roll_number": result.roll_number,
                "vertical_id": result.vertical_id,
                "attached_existing": result.attached_existing,
                "reactivated": result.reactivated,
                "google_display_name": result.google_display_name,
            }

        return _run_mutation(request, state, person, "VOLUNTEER_ADD", work)


@router.delete("/team/volunteers/{person_id}")
def remove_team_volunteer(
    person_id: int,
    vertical_id: Annotated[int, Query(ge=1)],
    request: Request,
    person: PersonDep,
) -> Response:
    """FR-ROS-05: AH removes their own volunteer from one vertical."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "VOLUNTEER_REMOVE", person_id)

        def work() -> tuple[int, dict[str, Any]]:
            result = volunteer_roster.remove_volunteer_from_vertical(
                state.connection,
                actor_person_id=person.person_id,
                person_id=person_id,
                vertical_id=vertical_id,
                now=state.now,
            )
            return 200, {
                "person_id": result.person_id,
                "vertical_id": result.vertical_id,
                "unassigned_task_ids": list(result.unassigned_task_ids),
                "deactivated": result.deactivated,
            }

        return _run_mutation(request, state, person, "VOLUNTEER_REMOVE", work)


def _leave_request_payload(view: leave_requests.LeaveRequestView) -> dict[str, object]:
    return {
        "id": view.id,
        "person_id": view.person_id,
        "person_name": view.person_name,
        "vertical_id": view.vertical_id,
        "vertical_name": view.vertical_name,
        "manager_id": view.manager_id,
        "status": view.status,
        "reason": view.reason,
        "requested_at": view.requested_at,
        "decided_by": view.decided_by,
        "decided_at": view.decided_at,
        "decision_note": view.decision_note,
    }


@router.post("/leave-requests", status_code=201)
def create_leave_request(
    body: LeaveRequestCreateBody,
    request: Request,
    person: PersonDep,
) -> Response:
    """FR-ROS-07: volunteer requests to leave one vertical."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "LEAVE_REQUEST_CREATE")

        def work() -> tuple[int, dict[str, Any]]:
            view = leave_requests.create_leave_request(
                state.connection,
                actor_person_id=person.person_id,
                vertical_id=body.vertical_id,
                reason=body.reason,
                now=state.now,
            )
            return 201, {"leave_request": _leave_request_payload(view)}

        return _run_mutation(request, state, person, "LEAVE_REQUEST_CREATE", work)


@router.get("/leave-requests")
def list_leave_requests(
    request: Request,
    person: PersonDep,
) -> dict[str, object]:
    """FR-ROS-07: volunteer sees own; AH sees pending requests to decide."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "LEAVE_REQUEST_LIST")
        _status, payload = _execute(
            lambda: (
                200,
                {
                    "leave_requests": [
                        _leave_request_payload(v)
                        for v in leave_requests.list_leave_requests(
                            state.connection, actor_person_id=person.person_id
                        )
                    ]
                },
            )
        )
    return payload


@router.post("/leave-requests/{request_id}/decision")
def decide_leave_request(
    request_id: int,
    body: LeaveRequestDecisionBody,
    request: Request,
    person: PersonDep,
) -> Response:
    """FR-ROS-07: AH approves or declines a volunteer's leave request."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "LEAVE_REQUEST_DECIDE", request_id)

        def work() -> tuple[int, dict[str, Any]]:
            view = leave_requests.decide_leave_request(
                state.connection,
                actor_person_id=person.person_id,
                request_id=request_id,
                decision=body.decision,
                note=body.note,
                now=state.now,
            )
            return 200, {"leave_request": _leave_request_payload(view)}

        return _run_mutation(request, state, person, "LEAVE_REQUEST_DECIDE", work)


@router.get("/team/{person_id}/members")
def team_members(
    person_id: int,
    request: Request,
    person: PersonDep,
    vertical_id: int | None = Query(default=None, ge=1),
) -> dict[str, object]:
    """FR-UI-04: a Head's drill-down into one own-vertical AH."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "TEAM_MEMBERS_READ", person_id)
        _status, payload = _execute(
            lambda: (
                200,
                team_payload(
                    team.team_members(
                        state.connection,
                        actor_person_id=person.person_id,
                        ah_person_id=person_id,
                        vertical_id=vertical_id,
                    )
                ),
            )
        )
    return payload


@router.get("/team/{person_id}/tasks")
def team_person_tasks(
    person_id: int,
    request: Request,
    person: PersonDep,
) -> dict[str, object]:
    """CR3: a subordinate's current tasks, read-only and scope-filtered."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "TEAM_PERSON_TASKS_READ", person_id)
        _status, payload = _execute(
            lambda: (
                200,
                person_tasks_payload(
                    team.person_tasks(
                        state.connection,
                        actor_person_id=person.person_id,
                        person_id=person_id,
                    )
                ),
            )
        )
    return payload


@router.get("/dashboard/admin")
def admin_dashboard(
    request: Request,
    person: PersonDep,
) -> dict[str, object]:
    """FR-UI-05: festival counts, backlog and stop/resume flags."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "DASHBOARD_ADMIN")
        view = dashboards.admin_dashboard(state.connection, now=state.now)
    return dashboard_admin_payload(view)


# ---------------------------------------------------------------------------
# Admin read routes (FR-UI-05, NFR-REL-06)
# ---------------------------------------------------------------------------


def _admin_page(
    request: Request,
    limit: int | None,
    offset: int,
) -> int:
    """Validate one Admin page request against the configured cap."""
    read = request.app.state.read_settings
    page_limit = read.admin_read_limit if limit is None else limit
    if page_limit < 1 or page_limit > read.admin_read_limit or offset < 0:
        raise ApiError("INVALID_REQUEST")
    return page_limit


@router.get("/admin/denials")
def admin_denials(
    request: Request,
    person: PersonDep,
    limit: int | None = Query(default=None),
    offset: int = Query(default=0),
) -> dict[str, object]:
    """The recorded denial ledger, newest first (FR-AUT-06)."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "ADMIN_DENIALS")
        page_limit = _admin_page(request, limit, offset)
        rows = read_models.denials_page(
            state.connection, limit=page_limit, offset=offset
        )
    return {"denials": list(rows), "limit": page_limit, "offset": offset}


@router.get("/admin/backlog")
def admin_backlog(
    request: Request,
    person: PersonDep,
) -> dict[str, object]:
    """NFR-REL-06: unprocessed bucket count and the oldest bucket's age."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "ADMIN_BACKLOG")
        summary = dashboards.backlog_summary(state.connection)
    return {"backlog": backlog_payload(summary)}


@router.get("/admin/attempts")
def admin_attempts(
    request: Request,
    person: PersonDep,
    limit: int | None = Query(default=None),
    offset: int = Query(default=0),
) -> dict[str, object]:
    """The processing-attempt ledger, newest first, without error text."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "ADMIN_ATTEMPTS")
        page_limit = _admin_page(request, limit, offset)
        rows = read_models.attempts_page(
            state.connection, limit=page_limit, offset=offset
        )
    return {"attempts": list(rows), "limit": page_limit, "offset": offset}


@router.get("/admin/otp-deliveries")
def admin_otp_deliveries(
    request: Request,
    person: PersonDep,
    limit: int | None = Query(default=None),
    offset: int = Query(default=0),
) -> dict[str, object]:
    """Sanitised OTP DM outcomes, newest first (D2; never the code)."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "ADMIN_OTP_DELIVERIES")
        page_limit = _admin_page(request, limit, offset)
        rows = read_models.otp_deliveries_page(
            state.connection, limit=page_limit, offset=offset
        )
    return {"deliveries": list(rows), "limit": page_limit, "offset": offset}


@router.get("/admin/config")
def admin_config(
    request: Request,
    person: PersonDep,
) -> dict[str, object]:
    """Configuration names with every value redacted (NFR-SEC-01)."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "ADMIN_CONFIG")
    return {"config": request.app.state.config.as_public_dict()}


@router.get("/admin/evaluation/export")
def admin_evaluation_export(
    request: Request,
    person: PersonDep,
) -> Response:
    """Labelled review data for evaluation (FR-REV-08)."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "ADMIN_EVALUATION_EXPORT")
        status, payload = _execute(
            lambda: (
                200,
                {
                    "proposals": [
                        eval_proposal_payload(item)
                        for item in review.list_reviewed_proposals_for_eval(
                            state.connection,
                            actor_person_id=person.person_id,
                            config=request.app.state.config,
                            consent_policy=privacy.consent_policy_from_notice(
                                request.app.state.privacy_notice,
                                festival_id=request.app.state.festival_id,
                                required=True,
                            ),
                        )
                    ]
                },
            )
        )
    return _json_response(payload, status)


# ---------------------------------------------------------------------------
# System pause switches (owner decision C, Phase 12 D2)
# ---------------------------------------------------------------------------


@router.get("/admin/system")
def admin_system(
    request: Request,
    person: PersonDep,
) -> dict[str, object]:
    """The two operator switches (Admin only; owner decision B)."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "ADMIN_SYSTEM")
        view = system_control.read_state(state.connection)
    payload = system_payload(view)
    payload["ai"] = request.app.state.ai_status.as_payload()
    return payload


@router.post("/admin/system/pause")
def pause_system(
    body: SystemControlBody,
    request: Request,
    person: PersonDep,
) -> Response:
    """Pause processing or delivery; the other switch is untouched."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "ADMIN_SYSTEM_PAUSE")

        def work() -> tuple[int, dict[str, Any]]:
            view = system_control.pause(
                state.connection,
                control=body.control,
                actor_person_id=person.person_id,
                now=state.now,
            )
            return 200, system_payload(view)

        return _run_mutation(request, state, person, "ADMIN_SYSTEM_PAUSE", work)


@router.post("/admin/system/resume")
def resume_system(
    body: SystemControlBody,
    request: Request,
    person: PersonDep,
) -> Response:
    """Resume processing or delivery; the other switch is untouched."""
    with _request_state(request) as state:
        _authorize(state.connection, person, "ADMIN_SYSTEM_RESUME")

        def work() -> tuple[int, dict[str, Any]]:
            view = system_control.resume(
                state.connection,
                control=body.control,
                actor_person_id=person.person_id,
                now=state.now,
            )
            return 200, system_payload(view)

        return _run_mutation(request, state, person, "ADMIN_SYSTEM_RESUME", work)
