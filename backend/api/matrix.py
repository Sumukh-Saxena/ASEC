"""The route authorization matrix (W3; FR-AUT-01/02/04/06, AC-20).

Every route the app registers has exactly one row here, and every operation is
reachable through exactly one route. ``authorize_route`` is the single
route-level gate: it re-reads the caller's current role from the roster, records
a denial in ``authorization_denial`` before raising, and never grants anything
the domain service would refuse. The service remains authoritative for
ownership, vertical membership and state; this table answers only "may this
role touch this route at all?".

Reasons are the stable route-level vocabulary in the plan:
``NOT_ROLE``, ``NOT_OWNER``, ``NOT_VERTICAL``, ``INACTIVE``, ``NOT_RECIPIENT``.
A service keeps its own finer reasons (for example ``NOT_IN_VERTICAL``).
"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass

from backend.authorization import record_denial

#: FR-AUT-04 remains the four-column SRS role matrix.
ROLE_ORDER: tuple[str, ...] = ("Admin", "Head", "AH", "Volunteer")
ALL_ROLES = frozenset(ROLE_ORDER)
FC_FCO_ROLES = frozenset({"FC", "FCO"})
SIGNED_IN_ROLES = ALL_ROLES | FC_FCO_ROLES
REVIEW_ROLES = frozenset({"Admin", "Head", "AH"})
VOLUNTEER_ROLES = frozenset({"Volunteer"})
ADMIN_ROLES = frozenset({"Admin"})

REASON_NOT_ROLE = "NOT_ROLE"
REASON_NOT_OWNER = "NOT_OWNER"
REASON_NOT_VERTICAL = "NOT_VERTICAL"
REASON_INACTIVE = "INACTIVE"
REASON_NOT_RECIPIENT = "NOT_RECIPIENT"
REASON_PHONE_REQUIRED = "PHONE_REQUIRED"

#: Operations a Volunteer may call before completing phone onboarding.
PHONE_ONBOARDING_EXEMPT_OPERATIONS = frozenset(
    {
        "ME",
        "ME_PHONE_UPDATE",
        "AUTH_LOGOUT",
        "DISCORD_OAUTH_START",
        "ME_CONSENT_READ",
        "ME_CONSENT_ACCEPT",
    }
)

#: The only reason tokens a route-level denial may carry (plan §4.4).
STABLE_REASONS = frozenset(
    {
        REASON_NOT_ROLE,
        REASON_NOT_OWNER,
        REASON_NOT_VERTICAL,
        REASON_INACTIVE,
        REASON_NOT_RECIPIENT,
        REASON_PHONE_REQUIRED,
    }
)

#: Subject type recorded with a route-level denial.
SUBJECT_NONE = "NONE"
SUBJECT_PERSON = "PERSON"
SUBJECT_SESSION = "SESSION"
SUBJECT_TASK = "TASK"
SUBJECT_PROPOSAL = "PROPOSAL"
SUBJECT_APPROVAL_REQUEST = "APPROVAL_REQUEST"
SUBJECT_NOTIFICATION = "NOTIFICATION"
SUBJECT_PUSH_ENDPOINT = "PUSH_ENDPOINT"
SUBJECT_ADMIN = "ADMIN"
SUBJECT_FESTIVAL_TASK = "FESTIVAL_TASK"
SUBJECT_TASK_ESCALATION = "TASK_ESCALATION"


class RouteAuthorizationError(Exception):
    """The caller's current role may not use this route (recorded first)."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


class CellKind:
    """The SRS matrix cell vocabulary, normalised to five machine values."""

    YES = "YES"
    OWN = "OWN"
    SCOPE = "SCOPE"
    OVERRIDE = "OVERRIDE"
    NO = "NO"
    ALL = frozenset({YES, OWN, SCOPE, OVERRIDE, NO})


@dataclass(frozen=True)
class Cell:
    """One FR-AUT-04 cell: the exact wording plus its normalised kind.

    ``needs_owner`` marks a cell whose SRS wording has more than one reading.
    The report lists those cells; the code uses the more restrictive reading.
    """

    kind: str
    wording: str
    needs_owner: bool = False

    def __post_init__(self) -> None:
        if self.kind not in CellKind.ALL:
            raise ValueError(f"unknown matrix cell kind {self.kind!r}")
        if self.wording.strip() == "":
            raise ValueError("a matrix cell needs its SRS wording")


@dataclass(frozen=True)
class MatrixOperation:
    """One row of the FR-AUT-04 table and the routes that implement it."""

    name: str
    srs_wording: str
    subject_type: str
    cells: Mapping[str, Cell]
    route_operations: tuple[str, ...] = ()
    note: str = ""


def _cells(
    admin: Cell,
    head: Cell,
    ah: Cell,
    volunteer: Cell,
) -> Mapping[str, Cell]:
    return {"Admin": admin, "Head": head, "AH": ah, "Volunteer": volunteer}


#: The twelve FR-AUT-04 rows, in SRS order. ``O12-5`` is binding: the cells
#: added by O7-3, O7-5 and O8-1 are part of the production baseline, so Admin's
#: "Accept or deny an assigned task; update own work status" cell is OVERRIDE
#: (O7-3/O7-5) even though the printed SRS table shows "—".
FR_AUT_OPERATIONS: tuple[MatrixOperation, ...] = (
    MatrixOperation(
        name="REVIEW_OWN_PROPOSAL",
        srs_wording="Receive and review own proposals",
        subject_type=SUBJECT_PROPOSAL,
        cells=_cells(
            Cell(CellKind.OVERRIDE, "Override"),
            Cell(CellKind.YES, "Yes"),
            Cell(CellKind.YES, "Yes"),
            Cell(CellKind.NO, "—"),
        ),
        route_operations=("PROPOSAL_VIEW",),
        note="'Own' is the proposal's reviewer/sender (Phase 6 routing).",
    ),
    MatrixOperation(
        name="DECIDE_PROPOSAL",
        srs_wording="Edit, accept or reject a proposal",
        subject_type=SUBJECT_PROPOSAL,
        cells=_cells(
            Cell(CellKind.OVERRIDE, "Override"),
            Cell(CellKind.OWN, "Own proposals"),
            Cell(CellKind.OWN, "Own proposals"),
            Cell(CellKind.NO, "—"),
        ),
        route_operations=("PROPOSAL_EDIT", "PROPOSAL_ACCEPT", "PROPOSAL_REJECT"),
        note="'Own proposals' = the proposal assigned to the actor as reviewer.",
    ),
    MatrixOperation(
        name="CREATE_TASK_OWN_VERTICAL",
        srs_wording="Create a task in own vertical (by accepting)",
        subject_type=SUBJECT_PROPOSAL,
        cells=_cells(
            Cell(CellKind.YES, "Yes"),
            Cell(CellKind.YES, "Yes"),
            Cell(CellKind.YES, "Yes"),
            Cell(CellKind.NO, "—"),
        ),
        route_operations=("PROPOSAL_ACCEPT", "TASK_CREATE"),
        note=(
            "NEEDS-OWNER: 'own vertical' can mean (i) the proposal's source"
            " vertical must be one of the actor's current verticals, or (ii)"
            " the actor owns the proposal and the task is created in its source"
            " vertical. The service implements (ii); (i) would be a new domain"
            " rule. The more restrictive test uses (ii) and a reviewer in the"
            " source vertical. TASK_CREATE (owner decision 2026-12-04) requires"
            " the actor to be in the source vertical."
        ),
    ),
    MatrixOperation(
        name="RAISE_CROSS_VERTICAL",
        srs_wording="Raise a cross-vertical task",
        subject_type=SUBJECT_PROPOSAL,
        cells=_cells(
            Cell(CellKind.YES, "Yes"),
            Cell(CellKind.YES, "Directly"),
            Cell(CellKind.SCOPE, "By approval"),
            Cell(CellKind.NO, "—"),
        ),
        route_operations=("PROPOSAL_ACCEPT", "TASK_CREATE"),
        note="Head accepts directly; AH acceptance opens an approval request.",
    ),
    MatrixOperation(
        name="DECIDE_CROSS_VERTICAL",
        srs_wording="Approve or deny a cross-vertical request",
        subject_type=SUBJECT_APPROVAL_REQUEST,
        cells=_cells(
            Cell(CellKind.YES, "Yes"),
            Cell(CellKind.SCOPE, "Target vertical"),
            Cell(CellKind.SCOPE, "Target vertical"),
            Cell(CellKind.NO, "—"),
        ),
        route_operations=("APPROVAL_LIST", "APPROVAL_READ", "APPROVAL_DECIDE"),
        note=(
            "O8-1: Admin may decide any pending request without being a"
            " recipient. Listing and reading a request are part of this"
            " surface: the decision is impossible without seeing it."
        ),
    ),
    MatrixOperation(
        name="MANAGE_TASK",
        srs_wording="Edit, reassign or cancel a task",
        subject_type=SUBJECT_TASK,
        cells=_cells(
            Cell(CellKind.YES, "Yes"),
            Cell(
                CellKind.SCOPE,
                "Tasks they created, or whose responsible vertical is theirs",
            ),
            Cell(CellKind.SCOPE, "Tasks they created"),
            Cell(CellKind.NO, "—"),
        ),
        route_operations=(
            "TASK_EDIT",
            "TASK_REASSIGN",
            "TASK_CANCEL",
            "TASK_DECLINE",
        ),
    ),
    MatrixOperation(
        name="CLAIM_TASK",
        srs_wording="Claim an open task",
        subject_type=SUBJECT_TASK,
        cells=_cells(
            Cell(CellKind.NO, "—"),
            Cell(CellKind.NO, "—"),
            Cell(CellKind.NO, "—"),
            Cell(CellKind.SCOPE, "Own vertical"),
        ),
        route_operations=("TASK_CLAIM",),
    ),
    MatrixOperation(
        name="ASSIGNMENT_ACTION",
        srs_wording="Accept or deny an assigned task; update own work status",
        subject_type=SUBJECT_TASK,
        cells=_cells(
            Cell(CellKind.OVERRIDE, "— (O7-3/O7-5: override)"),
            Cell(CellKind.SCOPE, "Own assignments"),
            Cell(CellKind.SCOPE, "Own assignments"),
            Cell(CellKind.SCOPE, "Own assignments"),
        ),
        route_operations=("TASK_AGREEMENT", "TASK_STATUS"),
        note=(
            "The printed SRS cell for Admin is '—'; O7-3 (accept/deny on an"
            " assignee's behalf) and O7-5 (work-status override) add the Admin"
            " override cell, and O12-5 approves those additions."
        ),
    ),
    MatrixOperation(
        name="SEE_PROGRESS",
        srs_wording="See per-volunteer progress",
        subject_type=SUBJECT_TASK,
        cells=_cells(
            Cell(CellKind.YES, "All"),
            Cell(CellKind.SCOPE, "Own vertical"),
            Cell(
                CellKind.SCOPE,
                "Tasks they created, and volunteers under them",
            ),
            Cell(CellKind.SCOPE, "Own tasks only"),
        ),
        route_operations=(
            "TASK_LIST",
            "TASK_VIEW",
            "DASHBOARD_VOLUNTEER",
            "DASHBOARD_AH",
            "DASHBOARD_HEAD",
        ),
        note=(
            "Task visibility supplies the task half; the hierarchy half"
            " ('volunteers under them') is implemented by"
            " backend.visibility and tested in test_api_visibility.py. The"
            " three role dashboards read the same row, each restricted to its"
            " own role plus Admin's Yes/All cell."
        ),
    ),
    MatrixOperation(
        name="PUSH_ANNOUNCEMENT",
        srs_wording="Push announcements",
        subject_type=SUBJECT_PROPOSAL,
        cells=_cells(
            Cell(
                CellKind.NO,
                "—",
            ),
            Cell(CellKind.SCOPE, "To own vertical"),
            Cell(CellKind.SCOPE, "To volunteers under them"),
            Cell(CellKind.NO, "—"),
        ),
        route_operations=("PROPOSAL_ACCEPT",),
        note=(
            "There is no separate broadcast route; accepting the announcement"
            " is the operation. Owner decision A (Phase 12 D1): the SRS '—'"
            " stands for Admin, so"
            " :func:`authorize_proposal_acceptance` refuses an Admin's attempt"
            " to accept an ANNOUNCEMENT proposal and records the denial against"
            " this operation. All other Admin overrides are unchanged."
        ),
    ),
    MatrixOperation(
        name="VIEW_INTERNALS",
        srs_wording="View processing records, model results, configuration",
        subject_type=SUBJECT_ADMIN,
        cells=_cells(
            Cell(CellKind.YES, "Yes"),
            Cell(CellKind.NO, "—"),
            Cell(CellKind.NO, "—"),
            Cell(CellKind.NO, "—"),
        ),
        route_operations=(
            "ADMIN_DENIALS",
            "ADMIN_ATTEMPTS",
            "ADMIN_CONFIG",
            "ADMIN_EVALUATION_EXPORT",
            "DASHBOARD_ADMIN",
            "ADMIN_BACKLOG",
        ),
    ),
    MatrixOperation(
        name="CHANGE_ROSTER",
        srs_wording="Change roster data",
        subject_type=SUBJECT_PERSON,
        cells=_cells(
            Cell(CellKind.YES, "Yes"),
            Cell(CellKind.NO, "—"),
            Cell(CellKind.NO, "—"),
            Cell(CellKind.NO, "—"),
        ),
        route_operations=(),
        note=(
            "No MVP route: O12-4/FR-ROS-02. The matrix cell is data-only; the"
            " tests assert the gap rather than inventing a route."
        ),
    ),
)

MATRIX_OPERATIONS: Mapping[str, MatrixOperation] = {
    operation.name: operation for operation in FR_AUT_OPERATIONS
}


def _matrix_roles(*names: str) -> frozenset[str]:
    """The union of roles admitted by the named FR-AUT-04 rows."""
    roles: set[str] = set()
    for name in names:
        for role, cell in MATRIX_OPERATIONS[name].cells.items():
            if cell.kind != CellKind.NO:
                roles.add(role)
    return frozenset(roles)


# S2a adds the FCO approval authority as a route-level grant without changing
# any of the four existing FR-AUT-04 matrix columns.
FCO_CROSS_VERTICAL_APPROVAL_ROLES = _matrix_roles(
    "DECIDE_CROSS_VERTICAL"
) | {"FCO"}


@dataclass(frozen=True)
class Operation:
    """One classified route surface.

    ``scope`` is the plain-language statement of who the row admits; it is
    documentation that the tests keep non-empty, not a rule the code reads.
    ``matrix_operations`` names the FR-AUT-04 rows this route implements; the
    domain rows derive their role set from the matrix, so there is no second
    copy of the 12x4 table.
    """

    name: str
    scope: str
    subject_type: str
    allowed_roles: frozenset[str]
    denial_reason: str
    matrix_operations: tuple[str, ...] = ()
    public: bool = False


def _role_operation(
    name: str,
    scope: str,
    subject_type: str,
    roles: frozenset[str] | None = None,
    *,
    matrix_operations: tuple[str, ...] = (),
) -> Operation:
    if roles is None:
        roles = _matrix_roles(*matrix_operations)
    return Operation(
        name=name,
        scope=scope,
        subject_type=subject_type,
        allowed_roles=roles,
        denial_reason=REASON_NOT_ROLE,
        matrix_operations=matrix_operations,
    )


def _public_operation(name: str, scope: str, subject_type: str) -> Operation:
    return Operation(
        name=name,
        scope=scope,
        subject_type=subject_type,
        allowed_roles=frozenset(),
        denial_reason=REASON_NOT_ROLE,
        public=True,
    )


#: Routes that no FR-AUT-04 row describes: they either are public, act on the
#: caller's own session/identity, act on the caller's own notifications and
#: devices, or read the caller's own reporting hierarchy (the team view). They
#: keep an explicit role set instead of deriving one from the matrix, so the
#: matrix is exactly the twelve SRS rows and nothing else.
NON_MATRIX_ROUTE_OPERATIONS: frozenset[str] = frozenset(
    {
        "HEALTH",
        "READINESS",
        "AUTH_GOOGLE",
        "AUTH_DEV_LOGIN",
        "AUTH_LOGOUT",
        "DISCORD_OAUTH_START",
        "DISCORD_OAUTH_CALLBACK",
        "DISCORD_OAUTH_CONFIRM",
        "DISCORD_INTERACTIONS",
        "PRIVACY_NOTICE",
        "ME",
        "ME_MANAGER",
        "ME_PHONE_UPDATE",
        "ME_CONSENT_READ",
        "ME_CONSENT_ACCEPT",
        "VERTICAL_LIST",
        "FESTIVAL_OVERVIEW",
        "FESTIVAL_HEADS_DIRECTORY",
        "AH_CONTACT_LOOKUP",
        "COORDINATION_TRACKING",
        "COORDINATION_TASK_READ",
        "COORDINATION_NUDGE",
        "FESTIVAL_TASK_CREATE",
        "FESTIVAL_TASK_ASSIGNEES",
        "FESTIVAL_TASK_LIST_ASSIGNED_BY",
        "FESTIVAL_TASK_LIST_ASSIGNED_TO",
        "FESTIVAL_TASK_STATUS",
        "FESTIVAL_TASK_CANCEL",
        "TASK_DELEGATE",
        "TASK_DELEGATION_CANDIDATES",
        "TASK_DELEGATION_LIST",
        "MY_DELEGATION_LIST",
        "TASK_HISTORY",
        "DELEGATION_VIEW",
        "DELEGATION_AGREEMENT",
        "DELEGATION_STATUS",
        "DELEGATION_CANCEL",
        "DELEGATION_REASSIGN",
        "FESTIVAL_ANNOUNCEMENT_PUBLISH",
        "FESTIVAL_ANNOUNCEMENT_FEED",
        "FESTIVAL_ANNOUNCEMENT_SENT",
        "COORDINATION_ESCALATION_RAISE",
        "COORDINATION_ESCALATION_LIST",
        "COORDINATION_ESCALATION_READ",
        "COORDINATION_ESCALATION_STATUS",
        "COORDINATION_ESCALATION_ACTION",
        "APPROVAL_OVERRIDE",
        "TEAM_READ",
        "TEAM_MEMBERS_READ",
        "TEAM_PERSON_TASKS_READ",
        "VOLUNTEER_ADD",
        "VOLUNTEER_REMOVE",
        "LEAVE_REQUEST_CREATE",
        "LEAVE_REQUEST_LIST",
        "LEAVE_REQUEST_DECIDE",
        "VERTICAL_AH_LIST",
        "VERTICAL_HEAD_LIST",
        "VERTICAL_MEMBER_LIST",
        "VERTICAL_VOLUNTEER_LIST",
        "NOTIFICATION_LIST",
        "NOTIFICATION_READ",
        "PUSH_ENDPOINT_REGISTER",
        "PUSH_ENDPOINT_DEACTIVATE",
        "ADMIN_SYSTEM",
        "ADMIN_SYSTEM_PAUSE",
        "ADMIN_SYSTEM_RESUME",
        "ADMIN_OTP_DELIVERIES",
    }
)

_OPERATION_LIST: tuple[Operation, ...] = (
    _public_operation("HEALTH", "any caller; liveness only", SUBJECT_NONE),
    _public_operation("READINESS", "any caller; read-only service readiness", SUBJECT_NONE),
    _public_operation(
        "AUTH_GOOGLE",
        "any caller; Firebase Google ID token exchange",
        SUBJECT_PERSON,
    ),
    _public_operation(
        "AUTH_DEV_LOGIN",
        "local-only dev login when explicitly enabled",
        SUBJECT_PERSON,
    ),
    _role_operation(
        "DISCORD_OAUTH_START",
        "any signed-in person starts optional Discord account linking",
        SUBJECT_PERSON,
        SIGNED_IN_ROLES,
    ),
    _public_operation(
        "DISCORD_OAUTH_CALLBACK",
        "Discord OAuth2 callback guarded by single-use state token",
        SUBJECT_PERSON,
    ),
    _public_operation(
        "DISCORD_OAUTH_CONFIRM",
        "user confirms linking Discord ID using short-lived confirm token",
        SUBJECT_PERSON,
    ),
    _public_operation(
        "DISCORD_INTERACTIONS",
        "Discord slash-command webhook verified by Ed25519 signature",
        SUBJECT_TASK,
    ),
    _public_operation(
        "PRIVACY_NOTICE", "any caller reads the current privacy notice", SUBJECT_NONE
    ),
    _role_operation(
        "AUTH_LOGOUT", "any signed-in person revokes their own session",
        SUBJECT_SESSION, SIGNED_IN_ROLES,
    ),
    _role_operation(
        "ME", "any signed-in person reads their own identity",
        SUBJECT_PERSON, SIGNED_IN_ROLES,
    ),
    _role_operation(
        "ME_MANAGER",
        "any signed-in person reads their own direct manager (only while active)",
        SUBJECT_PERSON, SIGNED_IN_ROLES,
    ),
    _role_operation(
        "ME_PHONE_UPDATE",
        "a volunteer saves their own phone number during onboarding (FR-ROS-08)",
        SUBJECT_PERSON,
        SIGNED_IN_ROLES,
    ),
    _role_operation(
        "ME_CONSENT_READ", "a signed-in person reads their own consent",
        SUBJECT_PERSON, SIGNED_IN_ROLES,
    ),
    _role_operation(
        "ME_CONSENT_ACCEPT", "a signed-in person records their own consent",
        SUBJECT_PERSON, SIGNED_IN_ROLES,
    ),
    _role_operation(
        "VERTICAL_LIST",
        "any signed-in role reads vertical ids and names for pickers",
        SUBJECT_NONE,
        SIGNED_IN_ROLES,
    ),
    _role_operation(
        "FESTIVAL_OVERVIEW",
        "FC/FCO read aggregate festival progress and responsible Heads",
        SUBJECT_NONE,
        FC_FCO_ROLES,
    ),
    _role_operation(
        "FESTIVAL_HEADS_DIRECTORY",
        "FC/FCO read the organization-wide active Heads directory",
        SUBJECT_NONE,
        FC_FCO_ROLES,
    ),
    _role_operation(
        "AH_CONTACT_LOOKUP",
        "FC or FCO reads active AH contacts in one selected vertical",
        SUBJECT_NONE,
        frozenset({"FC", "FCO"}),
    ),
    _role_operation(
        "COORDINATION_TRACKING",
        "an FCO reads pending/decided cross-vertical requests and outstanding work",
        SUBJECT_NONE,
        frozenset({"FCO"}),
    ),
    _role_operation(
        "COORDINATION_TASK_READ",
        "an FCO reads one cross-vertical task detail without volunteer details",
        SUBJECT_TASK,
        frozenset({"FCO"}),
    ),
    _role_operation(
        "COORDINATION_NUDGE",
        "an FCO sends one explicit in-app nudge to an item's current Head/AH targets",
        SUBJECT_NONE,
        frozenset({"FCO"}),
    ),
    _role_operation(
        "FESTIVAL_TASK_CREATE",
        "an FC assigns one festival-level task to an active Head or FCO",
        SUBJECT_FESTIVAL_TASK,
        frozenset({"FC"}),
    ),
    _role_operation(
        "FESTIVAL_TASK_ASSIGNEES",
        "an FC reads active Head/FCO identities for task assignment",
        SUBJECT_NONE,
        frozenset({"FC"}),
    ),
    _role_operation(
        "FESTIVAL_TASK_LIST_ASSIGNED_BY",
        "an FC lists only the festival tasks they assigned",
        SUBJECT_FESTIVAL_TASK,
        frozenset({"FC"}),
    ),
    _role_operation(
        "FESTIVAL_TASK_LIST_ASSIGNED_TO",
        "a Head or FCO lists the festival tasks assigned to them",
        SUBJECT_FESTIVAL_TASK,
        frozenset({"Head", "FCO"}),
    ),
    _role_operation(
        "FESTIVAL_TASK_STATUS",
        "the Head/FCO assignee advances their own festival task status",
        SUBJECT_FESTIVAL_TASK,
        frozenset({"Head", "FCO"}),
    ),
    _role_operation(
        "FESTIVAL_TASK_CANCEL",
        "the assigning FC cancels their own unfinished festival task",
        SUBJECT_FESTIVAL_TASK,
        frozenset({"FC"}),
    ),
    _role_operation(
        "FESTIVAL_ANNOUNCEMENT_PUBLISH",
        "an FC or FCO publishes an announcement to selected vertical audiences",
        SUBJECT_NONE,
        FC_FCO_ROLES,
    ),
    _role_operation(
        "FESTIVAL_ANNOUNCEMENT_FEED",
        "a signed-in person reads festival announcements addressed to their verticals",
        SUBJECT_NONE,
        SIGNED_IN_ROLES,
    ),
    _role_operation(
        "FESTIVAL_ANNOUNCEMENT_SENT",
        "an FC or FCO reads only announcements they sent",
        SUBJECT_NONE,
        FC_FCO_ROLES,
    ),
    _role_operation(
        "COORDINATION_ESCALATION_RAISE",
        "an involved Head or AH escalates eligible cross-vertical work to FCO",
        SUBJECT_TASK_ESCALATION,
        frozenset({"Head", "AH"}),
    ),
    _role_operation(
        "COORDINATION_ESCALATION_LIST",
        "an FCO reads the organisation-wide escalation inbox",
        SUBJECT_TASK_ESCALATION,
        frozenset({"FCO"}),
    ),
    _role_operation(
        "COORDINATION_ESCALATION_READ",
        "an FCO reads escalation detail or its raiser reads status",
        SUBJECT_TASK_ESCALATION,
        frozenset({"Head", "AH", "FCO"}),
    ),
    _role_operation(
        "COORDINATION_ESCALATION_STATUS",
        "any FCO advances an escalation by one state",
        SUBJECT_TASK_ESCALATION,
        frozenset({"FCO"}),
    ),
    _role_operation(
        "COORDINATION_ESCALATION_ACTION",
        "any FCO records an escalation coordination action",
        SUBJECT_TASK_ESCALATION,
        frozenset({"FCO"}),
    ),
    _role_operation(
        "TEAM_READ",
        "FC/FCO read the Heads directory; a Head reads own-vertical AHs;"
        " an AH reads own volunteer reports",
        SUBJECT_PERSON,
        frozenset({"FC", "FCO", "Head", "AH"}),
    ),
    _role_operation(
        "TEAM_MEMBERS_READ",
        "FC/FCO/Head read the next team layer below one person in scope",
        SUBJECT_PERSON,
        frozenset({"FC", "FCO", "Head"}),
    ),
    _role_operation(
        "TEAM_PERSON_TASKS_READ",
        "FC/FCO/Head/AH read the current tasks of one person in their scope",
        SUBJECT_PERSON,
        frozenset({"FC", "FCO", "Head", "AH"}),
    ),
    _role_operation(
        "VOLUNTEER_ADD",
        "an AH adds a volunteer (name and roll number only) to their own vertical",
        SUBJECT_PERSON,
        frozenset({"AH"}),
    ),
    _role_operation(
        "VOLUNTEER_REMOVE",
        "an AH removes their own volunteer from a vertical",
        SUBJECT_PERSON,
        frozenset({"AH"}),
    ),
    _role_operation(
        "LEAVE_REQUEST_CREATE",
        "a volunteer requests to leave one of their verticals",
        SUBJECT_PERSON,
        frozenset({"Volunteer"}),
    ),
    _role_operation(
        "LEAVE_REQUEST_LIST",
        "a volunteer lists own leave requests; an AH lists pending ones for them",
        SUBJECT_PERSON,
        frozenset({"Volunteer", "AH"}),
    ),
    _role_operation(
        "LEAVE_REQUEST_DECIDE",
        "the volunteer's AH in that vertical approves or declines the leave request",
        SUBJECT_PERSON,
        frozenset({"AH"}),
    ),
    _role_operation(
        "VERTICAL_AH_LIST",
        "a Head or AH reads active AH names of one vertical for assignment (CR1)",
        SUBJECT_NONE,
        frozenset({"Head", "AH"}),
    ),
    _role_operation(
        "VERTICAL_HEAD_LIST",
        "a Head reads active Head names of one vertical for cross-vertical assignment",
        SUBJECT_NONE,
        frozenset({"Head"}),
    ),
    _role_operation(
        "VERTICAL_MEMBER_LIST",
        "an FCO reads active AH and Volunteer names/roll numbers of one vertical for assignment",
        SUBJECT_NONE,
        frozenset({"FCO"}),
    ),
    _role_operation(
        "VERTICAL_VOLUNTEER_LIST",
        "FC/FCO read active volunteers and phone numbers of one vertical",
        SUBJECT_NONE,
        FC_FCO_ROLES,
    ),
    _role_operation(
        "TASK_CREATE",
        "an FC creates a festival task, an FCO creates an INTERNAL task in any"
        " vertical, or an AH/Head creates a task in their own vertical",
        SUBJECT_TASK,
        frozenset({"FC", "Head", "AH", "FCO"}),
        matrix_operations=("CREATE_TASK_OWN_VERTICAL", "RAISE_CROSS_VERTICAL"),
    ),
    _role_operation(
        "TASK_LIST", "every role; the service filters by visibility",
        SUBJECT_TASK, SIGNED_IN_ROLES, matrix_operations=("SEE_PROGRESS",),
    ),
    _role_operation(
        "TASK_VIEW", "every role; the service filters by visibility",
        SUBJECT_TASK, SIGNED_IN_ROLES, matrix_operations=("SEE_PROGRESS",),
    ),
    _role_operation(
        "TASK_CLAIM", "a Volunteer claims an open task in their vertical",
        SUBJECT_TASK, matrix_operations=("CLAIM_TASK",),
    ),
    _role_operation(
        "TASK_AGREEMENT", "every role answers their own assignment",
        SUBJECT_TASK, SIGNED_IN_ROLES, matrix_operations=("ASSIGNMENT_ACTION",),
    ),
    _role_operation(
        "TASK_STATUS", "every role advances their own work status",
        SUBJECT_TASK, SIGNED_IN_ROLES, matrix_operations=("ASSIGNMENT_ACTION",),
    ),
    _role_operation(
        "TASK_EDIT", "Admin, the creator or an authorized responsible Head",
        SUBJECT_TASK,
        frozenset({"Admin", "FCO", "Head", "AH"}),
        matrix_operations=("MANAGE_TASK",),
    ),
    _role_operation(
        "TASK_REASSIGN", "Admin, the creator or an authorized responsible Head",
        SUBJECT_TASK,
        frozenset({"Admin", "FCO", "Head", "AH"}),
        matrix_operations=("MANAGE_TASK",),
    ),
    _role_operation(
        "TASK_CANCEL", "Admin, the creator or an authorized responsible Head",
        SUBJECT_TASK,
        frozenset({"Admin", "FC", "FCO", "Head", "AH"}),
        matrix_operations=("MANAGE_TASK",),
    ),
    _role_operation(
        "TASK_DELEGATE",
        "an FC/FCO/Head/AH delegates an assigned or delegated task assignment",
        SUBJECT_TASK,
        frozenset({"FC", "FCO", "Head", "AH"}),
    ),
    _role_operation(
        "TASK_DELEGATION_CANDIDATES",
        "a leader reads eligible recipients for an accepted responsibility",
        SUBJECT_TASK,
        frozenset({"FC", "FCO", "Head", "AH"}),
    ),
    _role_operation(
        "TASK_DELEGATION_LIST",
        "a signed-in participant lists delegations of a task or their own",
        SUBJECT_TASK,
        SIGNED_IN_ROLES,
    ),
    _role_operation(
        "MY_DELEGATION_LIST",
        "a signed-in person lists delegations they participate in",
        SUBJECT_TASK,
        SIGNED_IN_ROLES,
    ),
    _role_operation(
        "TASK_HISTORY",
        "a signed-in task viewer reads the task's history",
        SUBJECT_TASK,
        SIGNED_IN_ROLES,
    ),
    _role_operation(
        "DELEGATION_VIEW",
        "a signed-in participant reads one delegation in their scope",
        SUBJECT_TASK,
        SIGNED_IN_ROLES,
    ),
    _role_operation(
        "DELEGATION_AGREEMENT",
        "the delegated recipient answers a delegation",
        SUBJECT_TASK,
        SIGNED_IN_ROLES,
    ),
    _role_operation(
        "DELEGATION_STATUS",
        "the delegated recipient advances work status",
        SUBJECT_TASK,
        SIGNED_IN_ROLES,
    ),
    _role_operation(
        "DELEGATION_CANCEL",
        "the delegator or Admin cancels a delegation and its descendants",
        SUBJECT_TASK,
        frozenset({"Admin", "FC", "FCO", "Head", "AH"}),
    ),
    _role_operation(
        "DELEGATION_REASSIGN",
        "the delegator or Admin reassigns a delegation to another eligible person",
        SUBJECT_TASK,
        frozenset({"Admin", "FC", "FCO", "Head", "AH"}),
    ),
    _role_operation(
        "TASK_DECLINE",
        "the Head of the responsible vertical declines a Head-created"
        " cross-vertical task before acceptance",
        SUBJECT_TASK,
        frozenset({"Head"}),
        matrix_operations=("MANAGE_TASK",),
    ),
    _role_operation(
        "PROPOSAL_VIEW", "the reviewer or an Admin; the service re-checks",
        SUBJECT_PROPOSAL, matrix_operations=("REVIEW_OWN_PROPOSAL",),
    ),
    _role_operation(
        "PROPOSAL_EDIT", "the reviewer or an Admin; the service re-checks",
        SUBJECT_PROPOSAL, matrix_operations=("DECIDE_PROPOSAL",),
    ),
    _role_operation(
        "PROPOSAL_ACCEPT",
        "the reviewer or an Admin; the service re-checks scope and approval",
        SUBJECT_PROPOSAL,
        matrix_operations=(
            "DECIDE_PROPOSAL",
            "CREATE_TASK_OWN_VERTICAL",
            "RAISE_CROSS_VERTICAL",
            "PUSH_ANNOUNCEMENT",
        ),
    ),
    _role_operation(
        "PROPOSAL_REJECT", "the reviewer or an Admin; the service re-checks",
        SUBJECT_PROPOSAL, matrix_operations=("DECIDE_PROPOSAL",),
    ),
    _role_operation(
        "APPROVAL_LIST", "an approval recipient (AH/Head), an FCO, or an Admin",
        SUBJECT_APPROVAL_REQUEST,
        FCO_CROSS_VERTICAL_APPROVAL_ROLES,
        matrix_operations=("DECIDE_CROSS_VERTICAL",),
    ),
    _role_operation(
        "APPROVAL_READ", "an approval recipient (AH/Head), an FCO, or an Admin",
        SUBJECT_APPROVAL_REQUEST,
        FCO_CROSS_VERTICAL_APPROVAL_ROLES,
        matrix_operations=("DECIDE_CROSS_VERTICAL",),
    ),
    _role_operation(
        "APPROVAL_DECIDE", "an approval recipient (AH/Head), an FCO, or an Admin",
        SUBJECT_APPROVAL_REQUEST,
        FCO_CROSS_VERTICAL_APPROVAL_ROLES,
        matrix_operations=("DECIDE_CROSS_VERTICAL",),
    ),
    _role_operation(
        "APPROVAL_OVERRIDE",
        "an FCO reopens and overrides one denied cross-vertical approval request",
        SUBJECT_APPROVAL_REQUEST,
        frozenset({"FCO"}),
    ),
    _role_operation(
        "DASHBOARD_VOLUNTEER",
        "the Volunteer dashboard; Admin may read every dashboard",
        SUBJECT_TASK,
        frozenset({"Admin", "Volunteer"}),
        matrix_operations=("SEE_PROGRESS",),
    ),
    _role_operation(
        "DASHBOARD_AH",
        "the AH dashboard; Admin may read every dashboard",
        SUBJECT_TASK,
        frozenset({"Admin", "AH"}),
        matrix_operations=("SEE_PROGRESS",),
    ),
    _role_operation(
        "DASHBOARD_HEAD",
        "the Head dashboard; Admin may read every dashboard",
        SUBJECT_TASK,
        frozenset({"Admin", "Head"}),
        matrix_operations=("SEE_PROGRESS",),
    ),
    _role_operation(
        "DASHBOARD_ADMIN",
        "the Admin dashboard (FR-UI-05)",
        SUBJECT_ADMIN,
        ADMIN_ROLES,
        matrix_operations=("VIEW_INTERNALS",),
    ),
    _role_operation(
        "ADMIN_BACKLOG",
        "the Admin backlog reading (NFR-REL-06)",
        SUBJECT_ADMIN,
        ADMIN_ROLES,
        matrix_operations=("VIEW_INTERNALS",),
    ),
    _role_operation(
        "NOTIFICATION_LIST", "any signed-in person; the service filters by owner",
        SUBJECT_NOTIFICATION, SIGNED_IN_ROLES,
    ),
    _role_operation(
        "NOTIFICATION_READ", "any signed-in person; the service checks the owner",
        SUBJECT_NOTIFICATION, SIGNED_IN_ROLES,
    ),
    _role_operation(
        "PUSH_ENDPOINT_REGISTER", "any signed-in person registers their own device",
        SUBJECT_PUSH_ENDPOINT, SIGNED_IN_ROLES,
    ),
    _role_operation(
        "PUSH_ENDPOINT_DEACTIVATE", "any signed-in person deactivates their own device",
        SUBJECT_PUSH_ENDPOINT, SIGNED_IN_ROLES,
    ),
    _role_operation(
        "ADMIN_DENIALS", "an Admin reads the denial ledger",
        SUBJECT_ADMIN, matrix_operations=("VIEW_INTERNALS",),
    ),
    _role_operation(
        "ADMIN_ATTEMPTS", "an Admin reads the processing-attempt ledger",
        SUBJECT_ADMIN, matrix_operations=("VIEW_INTERNALS",),
    ),
    _role_operation(
        "ADMIN_CONFIG", "an Admin reads the redacted configuration names",
        SUBJECT_ADMIN, matrix_operations=("VIEW_INTERNALS",),
    ),
    _role_operation(
        "ADMIN_EVALUATION_EXPORT", "an Admin exports labelled review data",
        SUBJECT_ADMIN, matrix_operations=("VIEW_INTERNALS",),
    ),
    _role_operation(
        "ADMIN_SYSTEM", "an Admin reads the two operator switches (owner D2)",
        SUBJECT_ADMIN, ADMIN_ROLES,
    ),
    _role_operation(
        "ADMIN_SYSTEM_PAUSE", "an Admin pauses processing or delivery (owner D2)",
        SUBJECT_ADMIN, ADMIN_ROLES,
    ),
    _role_operation(
        "ADMIN_SYSTEM_RESUME", "an Admin resumes processing or delivery (owner D2)",
        SUBJECT_ADMIN, ADMIN_ROLES,
    ),
    _role_operation(
        "ADMIN_OTP_DELIVERIES",
        "an Admin reads sanitised OTP delivery outcomes (never the code)",
        SUBJECT_ADMIN,
        ADMIN_ROLES,
    ),
)

OPERATIONS: Mapping[str, Operation] = {
    operation.name: operation for operation in _OPERATION_LIST
}

#: One row per registered (method, path). Keys are exactly what Starlette
#: reports, including the ``{parameter}`` style.
ROUTE_OPERATIONS: Mapping[tuple[str, str], str] = {
    ("GET", "/healthz"): "HEALTH",
    ("GET", "/readyz"): "READINESS",
    ("POST", "/auth/google"): "AUTH_GOOGLE",
    ("POST", "/auth/dev-login"): "AUTH_DEV_LOGIN",
    ("POST", "/auth/logout"): "AUTH_LOGOUT",
    ("GET", "/auth/discord/start"): "DISCORD_OAUTH_START",
    ("GET", "/auth/discord/callback"): "DISCORD_OAUTH_CALLBACK",
    ("POST", "/auth/discord/confirm"): "DISCORD_OAUTH_CONFIRM",
    ("POST", "/discord/interactions"): "DISCORD_INTERACTIONS",
    ("GET", "/privacy-notice"): "PRIVACY_NOTICE",
    ("GET", "/me"): "ME",
    ("GET", "/me/manager"): "ME_MANAGER",
    ("POST", "/me/phone"): "ME_PHONE_UPDATE",
    ("GET", "/me/consent"): "ME_CONSENT_READ",
    ("POST", "/me/consent"): "ME_CONSENT_ACCEPT",
    ("GET", "/verticals"): "VERTICAL_LIST",
    ("GET", "/verticals/{vertical_id}/ahs"): "VERTICAL_AH_LIST",
    ("GET", "/verticals/{vertical_id}/heads"): "VERTICAL_HEAD_LIST",
    ("GET", "/verticals/{vertical_id}/members"): "VERTICAL_MEMBER_LIST",
    ("GET", "/verticals/{vertical_id}/volunteers"): "VERTICAL_VOLUNTEER_LIST",
    ("GET", "/festival/overview"): "FESTIVAL_OVERVIEW",
    ("GET", "/festival/heads"): "FESTIVAL_HEADS_DIRECTORY",
    ("GET", "/verticals/{vertical_id}/ah-contacts"): "AH_CONTACT_LOOKUP",
    ("GET", "/coordination/tracking"): "COORDINATION_TRACKING",
    ("GET", "/coordination/tasks/{task_id}"): "COORDINATION_TASK_READ",
    ("POST", "/coordination/nudges"): "COORDINATION_NUDGE",
    ("POST", "/festival-tasks"): "FESTIVAL_TASK_CREATE",
    ("GET", "/festival-tasks/assignees"): "FESTIVAL_TASK_ASSIGNEES",
    ("GET", "/festival-tasks/assigned-by-me"): "FESTIVAL_TASK_LIST_ASSIGNED_BY",
    ("GET", "/festival-tasks/assigned-to-me"): "FESTIVAL_TASK_LIST_ASSIGNED_TO",
    ("POST", "/festival-tasks/{task_id}/status"): "FESTIVAL_TASK_STATUS",
    ("POST", "/festival-tasks/{task_id}/cancel"): "FESTIVAL_TASK_CANCEL",
    ("POST", "/festival-announcements"): "FESTIVAL_ANNOUNCEMENT_PUBLISH",
    ("GET", "/festival-announcements/feed"): "FESTIVAL_ANNOUNCEMENT_FEED",
    ("GET", "/festival-announcements/sent"): "FESTIVAL_ANNOUNCEMENT_SENT",
    ("POST", "/coordination/escalations"): "COORDINATION_ESCALATION_RAISE",
    ("GET", "/coordination/escalations"): "COORDINATION_ESCALATION_LIST",
    ("GET", "/coordination/escalations/{escalation_id}"): "COORDINATION_ESCALATION_READ",
    ("POST", "/coordination/escalations/{escalation_id}/status"): "COORDINATION_ESCALATION_STATUS",
    ("POST", "/coordination/escalations/{escalation_id}/actions"): "COORDINATION_ESCALATION_ACTION",
    ("GET", "/team"): "TEAM_READ",
    ("GET", "/team/{person_id}/members"): "TEAM_MEMBERS_READ",
    ("GET", "/team/{person_id}/tasks"): "TEAM_PERSON_TASKS_READ",
    ("POST", "/team/volunteers"): "VOLUNTEER_ADD",
    ("DELETE", "/team/volunteers/{person_id}"): "VOLUNTEER_REMOVE",
    ("POST", "/leave-requests"): "LEAVE_REQUEST_CREATE",
    ("GET", "/leave-requests"): "LEAVE_REQUEST_LIST",
    ("POST", "/leave-requests/{request_id}/decision"): "LEAVE_REQUEST_DECIDE",
    ("POST", "/tasks"): "TASK_CREATE",
    ("GET", "/tasks"): "TASK_LIST",
    ("GET", "/tasks/{task_id}"): "TASK_VIEW",
    ("POST", "/tasks/{task_id}/claims"): "TASK_CLAIM",
    ("POST", "/tasks/{task_id}/agreement"): "TASK_AGREEMENT",
    ("POST", "/tasks/{task_id}/status"): "TASK_STATUS",
    ("PATCH", "/tasks/{task_id}"): "TASK_EDIT",
    ("POST", "/tasks/{task_id}/reassign"): "TASK_REASSIGN",
    ("POST", "/tasks/{task_id}/cancel"): "TASK_CANCEL",
    ("POST", "/tasks/{task_id}/decline"): "TASK_DECLINE",
    ("POST", "/tasks/{task_id}/delegations"): "TASK_DELEGATE",
    ("GET", "/tasks/{task_id}/delegations/candidates"): "TASK_DELEGATION_CANDIDATES",
    ("GET", "/tasks/{task_id}/delegations"): "TASK_DELEGATION_LIST",
    ("GET", "/delegations"): "MY_DELEGATION_LIST",
    ("GET", "/tasks/{task_id}/history"): "TASK_HISTORY",
    ("GET", "/delegations/{delegation_id}"): "DELEGATION_VIEW",
    ("POST", "/delegations/{delegation_id}/agreement"): "DELEGATION_AGREEMENT",
    ("POST", "/delegations/{delegation_id}/status"): "DELEGATION_STATUS",
    ("POST", "/delegations/{delegation_id}/cancel"): "DELEGATION_CANCEL",
    ("POST", "/delegations/{delegation_id}/reassign"): "DELEGATION_REASSIGN",
    ("GET", "/proposals/{proposal_id}"): "PROPOSAL_VIEW",
    ("POST", "/proposals/{proposal_id}/edits"): "PROPOSAL_EDIT",
    ("POST", "/proposals/{proposal_id}/accept"): "PROPOSAL_ACCEPT",
    ("POST", "/proposals/{proposal_id}/reject"): "PROPOSAL_REJECT",
    ("GET", "/approvals"): "APPROVAL_LIST",
    ("GET", "/approvals/{request_id}"): "APPROVAL_READ",
    ("POST", "/approvals/{request_id}/decision"): "APPROVAL_DECIDE",
    ("POST", "/approvals/{request_id}/override"): "APPROVAL_OVERRIDE",
    ("GET", "/dashboard/volunteer"): "DASHBOARD_VOLUNTEER",
    ("GET", "/dashboard/ah"): "DASHBOARD_AH",
    ("GET", "/dashboard/head"): "DASHBOARD_HEAD",
    ("GET", "/dashboard/admin"): "DASHBOARD_ADMIN",
    ("GET", "/admin/backlog"): "ADMIN_BACKLOG",
    ("GET", "/notifications"): "NOTIFICATION_LIST",
    ("POST", "/notifications/{notification_id}/read"): "NOTIFICATION_READ",
    ("POST", "/push-endpoints"): "PUSH_ENDPOINT_REGISTER",
    ("DELETE", "/push-endpoints/{endpoint_id}"): "PUSH_ENDPOINT_DEACTIVATE",
    ("GET", "/admin/denials"): "ADMIN_DENIALS",
    ("GET", "/admin/attempts"): "ADMIN_ATTEMPTS",
    ("GET", "/admin/otp-deliveries"): "ADMIN_OTP_DELIVERIES",
    ("GET", "/admin/config"): "ADMIN_CONFIG",
    ("GET", "/admin/evaluation/export"): "ADMIN_EVALUATION_EXPORT",
    ("GET", "/admin/system"): "ADMIN_SYSTEM",
    ("POST", "/admin/system/pause"): "ADMIN_SYSTEM_PAUSE",
    ("POST", "/admin/system/resume"): "ADMIN_SYSTEM_RESUME",
}


def authorize_proposal_acceptance(
    connection: sqlite3.Connection,
    *,
    person_id: int,
    proposal_id: int,
) -> None:
    """Apply PUSH_ANNOUNCEMENT's strict Admin cell to an announcement accept.

    FR-AUT-04 gives Admin "—" on PUSH_ANNOUNCEMENT (owner decision A). The only
    surface for an announcement is ``POST /proposals/{id}/accept``, which is
    also the row-2 decision route where Admin has Override. This check runs
    after :func:`authorize_route` on the same connection: when the proposal is
    an announcement and the caller's *current* roster role is Admin, it records
    the denial against ``PUSH_ANNOUNCEMENT`` and raises. Every other caller and
    every other proposal type is left to the route table and the review
    service's own reviewer rule.
    """
    row = connection.execute(
        "SELECT ptype FROM proposal WHERE id = ?", (proposal_id,)
    ).fetchone()
    if row is None or str(row["ptype"]) != "ANNOUNCEMENT":
        return
    person = connection.execute(
        "SELECT role FROM person WHERE id = ?", (person_id,)
    ).fetchone()
    if person is None or str(person["role"]).strip() != "Admin":
        return
    record_denial(
        connection,
        actor_person_id=person_id,
        operation="PUSH_ANNOUNCEMENT",
        subject_type=SUBJECT_PROPOSAL,
        subject_id=proposal_id,
        reason=REASON_NOT_ROLE,
    )
    raise RouteAuthorizationError(REASON_NOT_ROLE)


def authorize_route(
    connection: sqlite3.Connection,
    *,
    person_id: int,
    operation: str,
    subject_id: int | None = None,
) -> None:
    """Admit or refuse one route for the caller's *current* roster role.

    The role is read from ``person`` on this connection, never from the token or
    a request header (FR-AUT-05). A refusal is recorded in its own committed
    transaction before :class:`RouteAuthorizationError` is raised (FR-AUT-06).
    """
    row = OPERATIONS[operation]
    if row.public:
        return

    person = connection.execute(
        "SELECT role, active, phone FROM person WHERE id = ?", (person_id,)
    ).fetchone()
    if person is None or int(person["active"]) != 1:
        record_denial(
            connection,
            actor_person_id=person_id,
            operation=row.name,
            subject_type=row.subject_type,
            subject_id=subject_id,
            reason=REASON_INACTIVE,
        )
        raise RouteAuthorizationError(REASON_INACTIVE)

    role = str(person["role"]).strip()
    if role not in row.allowed_roles:
        record_denial(
            connection,
            actor_person_id=person_id,
            operation=row.name,
            subject_type=row.subject_type,
            subject_id=subject_id,
            reason=row.denial_reason,
        )
        raise RouteAuthorizationError(row.denial_reason)

    if (
        role == "Volunteer"
        and operation not in PHONE_ONBOARDING_EXEMPT_OPERATIONS
        and (person["phone"] is None or str(person["phone"]).strip() == "")
    ):
        record_denial(
            connection,
            actor_person_id=person_id,
            operation=row.name,
            subject_type=row.subject_type,
            subject_id=subject_id,
            reason=REASON_PHONE_REQUIRED,
        )
        raise RouteAuthorizationError(REASON_PHONE_REQUIRED)
