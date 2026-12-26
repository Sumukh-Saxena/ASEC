"""Every registered route must have one matrix classification (W3).

FR-AUT-01/02 and plan §4.4: a route without a row in the operation table is an
unclassified surface, so this test fails rather than allowing a default-allow
route to ship. The table itself is in ``backend/api/matrix.py``; this test only
compares names, never imports the services.
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from backend.api.matrix import OPERATIONS, ROUTE_OPERATIONS  # noqa: E402
from tests.api_fixtures import ApiHarness, build_harness  # noqa: E402

_HTTP_METHODS = frozenset({"GET", "POST", "PATCH", "PUT", "DELETE"})


def _registered_routes(app: object) -> set[tuple[str, str]]:
    """Every (method, path) the app itself describes in its schema."""
    schema = app.openapi()  # type: ignore[attr-defined]
    return {
        (method.upper(), str(path))
        for path, operations in schema.get("paths", {}).items()
        for method in operations
        if method.upper() in _HTTP_METHODS
    }


@pytest.fixture()
def harness(tmp_path: Path) -> ApiHarness:
    return build_harness(tmp_path)


def test_every_registered_route_has_a_matrix_row(harness: ApiHarness) -> None:
    registered = _registered_routes(harness.app)
    assert registered, "the app exposed no routes at all"
    missing = sorted(registered - set(ROUTE_OPERATIONS))
    assert missing == []


def test_every_route_mapping_names_a_known_operation() -> None:
    unknown = {
        route: operation
        for route, operation in ROUTE_OPERATIONS.items()
        if operation not in OPERATIONS
    }
    assert unknown == {}


def test_every_operation_row_is_complete_and_uses_stable_reasons() -> None:
    allowed_reasons = {
        "NOT_ROLE",
        "NOT_OWNER",
        "NOT_VERTICAL",
        "INACTIVE",
        "NOT_RECIPIENT",
    }
    existing_roles = {"Admin", "Head", "AH", "Volunteer"}
    common_signed_in_routes = {
        "AUTH_LOGOUT",
        "DISCORD_OAUTH_START",
        "ME_PHONE_UPDATE",
        "ME",
        "ME_MANAGER",
        "ME_CONSENT_READ",
        "ME_CONSENT_ACCEPT",
        "VERTICAL_LIST",
        "NOTIFICATION_LIST",
        "NOTIFICATION_READ",
        "PUSH_ENDPOINT_REGISTER",
        "PUSH_ENDPOINT_DEACTIVATE",
        "FESTIVAL_ANNOUNCEMENT_FEED",
        "TASK_LIST", "TASK_VIEW", "TASK_AGREEMENT", "TASK_STATUS", "TASK_DELEGATION_LIST",
        "MY_DELEGATION_LIST", "TASK_HISTORY", "DELEGATION_VIEW", "DELEGATION_AGREEMENT",
        "DELEGATION_STATUS",
    }
    festival_route_roles = {
        "FESTIVAL_OVERVIEW": {"FC", "FCO"},
        "FESTIVAL_HEADS_DIRECTORY": {"FC", "FCO"},
        "AH_CONTACT_LOOKUP": {"FC", "FCO"},
        "TEAM_READ": {"FC", "FCO", "Head", "AH"},
        "TEAM_MEMBERS_READ": {"FC", "FCO", "Head"},
        "TEAM_PERSON_TASKS_READ": {"FC", "FCO", "Head", "AH"},
        "TASK_DELEGATE": {"FC", "FCO", "Head", "AH"},
        "TASK_DELEGATION_CANDIDATES": {"FC", "FCO", "Head", "AH"},
        "DELEGATION_CANCEL": {"Admin", "FC", "FCO", "Head", "AH"},
        "DELEGATION_REASSIGN": {"Admin", "FC", "FCO", "Head", "AH"},
        "TASK_EDIT": {"Admin", "FCO", "Head", "AH"},
        "TASK_REASSIGN": {"Admin", "FCO", "Head", "AH"},
        "TASK_CANCEL": {"Admin", "FC", "FCO", "Head", "AH"},
        "COORDINATION_TRACKING": {"FCO"},
        "COORDINATION_TASK_READ": {"FCO"},
        "COORDINATION_NUDGE": {"FCO"},
        "FESTIVAL_TASK_CREATE": {"FC"},
        "FESTIVAL_TASK_ASSIGNEES": {"FC"},
        "FESTIVAL_TASK_LIST_ASSIGNED_BY": {"FC"},
        "FESTIVAL_TASK_LIST_ASSIGNED_TO": {"Head", "FCO"},
        "FESTIVAL_TASK_STATUS": {"Head", "FCO"},
        "FESTIVAL_TASK_CANCEL": {"FC"},
        "FESTIVAL_ANNOUNCEMENT_PUBLISH": {"FC", "FCO"},
        "FESTIVAL_ANNOUNCEMENT_SENT": {"FC", "FCO"},
        "COORDINATION_ESCALATION_STATUS": {"FCO"},
        "COORDINATION_ESCALATION_ACTION": {"FCO"},
        "COORDINATION_ESCALATION_RAISE": {"Head", "AH"},
        "COORDINATION_ESCALATION_LIST": {"FCO"},
        "COORDINATION_ESCALATION_READ": {"Head", "AH", "FCO"},
        "APPROVAL_OVERRIDE": {"FCO"},
        "TASK_DECLINE": {"Head"},
        "TASK_CREATE": {"FC", "Head", "AH", "FCO"},
        "VERTICAL_MEMBER_LIST": {"FCO"},
        "VERTICAL_VOLUNTEER_LIST": {"FC", "FCO"},
    }
    # S2a: FCO is an added decider on the existing cross-vertical approval
    # surface. The twelve FR-AUT-04 rows keep their four columns; this explicit
    # grant is the route-level exception, not a fifth matrix column.
    fco_approval_roles = {"APPROVAL_LIST", "APPROVAL_READ", "APPROVAL_DECIDE"}
    for name, operation in OPERATIONS.items():
        assert operation.name == name
        assert operation.scope.strip() != ""
        assert operation.subject_type.strip() != ""
        if operation.public:
            assert operation.allowed_roles == frozenset()
        else:
            assert operation.allowed_roles, name
            assert operation.allowed_roles <= existing_roles | {"FC", "FCO"}
            if name in common_signed_in_routes:
                assert operation.allowed_roles == existing_roles | {"FC", "FCO"}
            elif name in festival_route_roles:
                assert operation.allowed_roles == festival_route_roles[name]
            elif name in fco_approval_roles:
                assert operation.allowed_roles == frozenset(
                    {"Admin", "Head", "AH", "FCO"}
                )
            else:
                assert not (operation.allowed_roles & {"FC", "FCO"})
            assert operation.denial_reason in allowed_reasons, name


def test_no_route_is_mapped_twice_to_the_same_operation() -> None:
    seen = list(ROUTE_OPERATIONS.values())
    duplicates = {name for name in seen if seen.count(name) > 1}
    assert duplicates == set()
