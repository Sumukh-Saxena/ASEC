"""``GET /team`` and ``GET /team/{person_id}/members`` (FR-UI-03/04).

The team view is read-only and hierarchy-based: a Head's first screen lists only
the AHs in their own vertical, and a drill-down into one AH lists that AH's
volunteers. An AH's first screen is their own volunteers. Every refusal is
server-side, recorded through the route gate or the service, and no response
carries phone, email or roll-number data.

Synthetic roster only (``seed_database`` + ``seed_team``).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from backend import team  # noqa: E402
from backend.db.connection import connect  # noqa: E402
from tests.api_fixtures import (  # noqa: E402
    ADMIN_ROLL,
    AH2_ROLL,
    AH_ROLL,
    HEAD2_ROLL,
    HEAD_ROLL,
    VOLUNTEER_ROLL,
    ApiHarness,
    add_person,
    build_harness,
    query,
    seed_team,
)


@pytest.fixture()
def harness(tmp_path: Path) -> ApiHarness:
    built = build_harness(tmp_path)
    seed_team(built.database)
    return built


def _headers(harness: ApiHarness, roll: str) -> dict[str, str]:
    return {"authorization": f"Bearer {harness.sign_in(roll)}"}


def _members(response: object) -> list[tuple[int, str, str]]:
    payload = response.json()  # type: ignore[attr-defined]
    return [
        (int(item["person_id"]), str(item["name"]), str(item["role"]))
        for item in payload["members"]
    ]


def _denials(harness: ApiHarness) -> list[str]:
    return [
        str(row["operation"])
        for row in query(
            harness.database,
            "SELECT operation FROM authorization_denial ORDER BY id",
        )
    ]


def test_an_inactive_head_is_refused_at_the_team_service_boundary(
    harness: ApiHarness,
) -> None:
    """FR-AUT-05/06: service checks current active roster, not only HTTP auth."""
    connection = connect(harness.database)
    try:
        row = connection.execute(
            "SELECT id FROM person WHERE lower(trim(role)) = 'head' ORDER BY id LIMIT 1"
        ).fetchone()
        assert row is not None
        head_id = int(row["id"])
        connection.execute("UPDATE person SET active = 0 WHERE id = ?", (head_id,))
        connection.commit()
        with pytest.raises(team.TeamAuthorizationError) as excinfo:
            team.team_overview(connection, actor_person_id=head_id)
        assert excinfo.value.reason == "NOT_VERTICAL"
    finally:
        connection.close()
    assert _denials(harness) == ["TEAM_READ"]


def test_a_head_sees_only_the_ahs_in_their_own_vertical(
    harness: ApiHarness,
) -> None:
    response = harness.call("GET", "/team", headers=_headers(harness, HEAD_ROLL))

    assert response.status == 200, response.body
    assert _members(response) == [
        (3, "AH One", "AH"),
        (9, "AH Two", "AH"),
    ]
    for item in response.json()["members"]:
        assert set(item) == {"person_id", "name", "role", "google_display_name", "phone"}


def test_a_head_drills_into_one_ah_to_see_that_ahs_volunteers(
    harness: ApiHarness,
) -> None:
    first = harness.call(
        "GET", "/team/3/members", headers=_headers(harness, HEAD_ROLL)
    )
    second = harness.call(
        "GET", "/team/9/members", headers=_headers(harness, HEAD_ROLL)
    )

    assert first.status == 200, first.body
    assert _members(first) == [
        (4, "Volunteer One", "Volunteer"),
        (7, "Volunteer Two", "Volunteer"),
    ]
    assert second.status == 200, second.body
    assert _members(second) == [(11, "Volunteer Four", "Volunteer")]


def test_a_head_sees_every_volunteer_reporting_to_their_ah(
    harness: ApiHarness,
) -> None:
    """OD-F-1: My Team is scoped to the vertical; cross-vertical manager is refused."""
    # AH 3 is in vertical 1 only, so assigning Volunteer Five in vertical 2
    # to report to AH 3 violates the per-vertical manager invariant.
    with pytest.raises(sqlite3.IntegrityError, match="person_vertical_manager_not_in_vertical"):
        add_person(
            harness.database,
            person_id=12,
            name="Volunteer Five",
            role="Volunteer",
            roll_number="R-VOL5",
            discord_id="100000000000000012",
            vertical_id=2,
            reports_to=3,
        )

    # Same-vertical volunteer reporting to AH 3 IS visible to Head 1.
    add_person(
        harness.database,
        person_id=12,
        name="Volunteer Five",
        role="Volunteer",
        roll_number="R-VOL5",
        discord_id="100000000000000012",
        vertical_id=1,
        reports_to=3,
    )

    response = harness.call(
        "GET", "/team/3/members", headers=_headers(harness, HEAD_ROLL)
    )

    assert response.status == 200, response.body
    assert (12, "Volunteer Five", "Volunteer") in _members(response)


def test_an_ah_sees_their_own_volunteers_directly(harness: ApiHarness) -> None:
    response = harness.call("GET", "/team", headers=_headers(harness, AH_ROLL))

    assert response.status == 200, response.body
    assert _members(response) == [
        (4, "Volunteer One", "Volunteer"),
        (7, "Volunteer Two", "Volunteer"),
    ]


def test_an_ah_sees_only_their_own_volunteers_not_another_ahs(
    harness: ApiHarness,
) -> None:
    response = harness.call("GET", "/team", headers=_headers(harness, AH2_ROLL))

    assert response.status == 200, response.body
    assert _members(response) == [(11, "Volunteer Four", "Volunteer")]


def test_a_volunteer_is_refused_both_team_routes_and_the_refusal_is_recorded(
    harness: ApiHarness,
) -> None:
    overview = harness.call(
        "GET", "/team", headers=_headers(harness, VOLUNTEER_ROLL)
    )
    drill = harness.call(
        "GET", "/team/3/members", headers=_headers(harness, VOLUNTEER_ROLL)
    )

    assert overview.status == 403
    assert drill.status == 403
    assert _denials(harness) == ["TEAM_READ", "TEAM_MEMBERS_READ"]


def test_an_ah_cannot_drill_into_a_team(harness: ApiHarness) -> None:
    response = harness.call(
        "GET", "/team/3/members", headers=_headers(harness, AH_ROLL)
    )

    assert response.status == 403
    assert _denials(harness) == ["TEAM_MEMBERS_READ"]


def test_a_head_cannot_drill_into_another_verticals_ah(
    harness: ApiHarness,
) -> None:
    """AH Two is in Head One's vertical; Head Two may not read that team."""
    response = harness.call(
        "GET", "/team/9/members", headers=_headers(harness, HEAD2_ROLL)
    )

    assert response.status == 403
    assert _denials(harness) == ["TEAM_MEMBERS_READ"]


def test_a_head_with_an_empty_team_gets_an_empty_list(
    harness: ApiHarness,
) -> None:
    response = harness.call("GET", "/team", headers=_headers(harness, HEAD2_ROLL))

    assert response.status == 200, response.body
    assert _members(response) == []


def test_drill_down_requires_an_ah_target(harness: ApiHarness) -> None:
    response = harness.call(
        "GET", "/team/4/members", headers=_headers(harness, HEAD_ROLL)
    )

    assert response.status == 403
    assert _denials(harness) == ["TEAM_MEMBERS_READ"]


def test_an_admin_is_refused_the_team_view(harness: ApiHarness) -> None:
    response = harness.call("GET", "/team", headers=_headers(harness, ADMIN_ROLL))

    assert response.status == 403
    assert _denials(harness) == ["TEAM_READ"]


@pytest.mark.parametrize("role,person_id", [("FC", 50), ("FCO", 51)])
def test_fc_fco_follow_the_vertical_reporting_chain(
    harness: ApiHarness, role: str, person_id: int
) -> None:
    connection = connect(harness.database)
    try:
        connection.execute(
            "INSERT INTO person (id, name, phone, role, active, roll_number)"
            " VALUES (?, ?, ?, ?, 1, ?)",
            (person_id, role, f"ph-{role}", role, f"R-{role}"),
        )
        heads = team.team_overview(connection, actor_person_id=person_id, vertical_id=1)
        assert 2 in {member.person_id for member in heads.members}
        ahs = team.team_members(
            connection, actor_person_id=person_id, ah_person_id=2, vertical_id=1,
        )
        assert 3 in {member.person_id for member in ahs.members}
        volunteers = team.team_members(
            connection, actor_person_id=person_id, ah_person_id=3, vertical_id=1,
        )
        assert {member.person_id for member in volunteers.members} == {4, 7}
    finally:
        connection.close()


def test_an_inactive_volunteer_is_not_listed(harness: ApiHarness) -> None:
    """Person 5 is inactive and reports to AH One; the roster excludes them."""
    response = harness.call(
        "GET", "/team/3/members", headers=_headers(harness, HEAD_ROLL)
    )

    ids = [item[0] for item in _members(response)]
    assert 5 not in ids
    assert ids == [4, 7]


def test_the_ah_target_must_be_in_the_heads_vertical_even_when_inactive(
    harness: ApiHarness,
) -> None:
    """An inactive AH is not part of the team; the drill-down is refused."""
    connection = None
    try:
        from backend.db.connection import connect

        connection = connect(harness.database)
        with connection:
            connection.execute("UPDATE person SET active = 0 WHERE id = 9")
    finally:
        if connection is not None:
            connection.close()

    response = harness.call(
        "GET", "/team/9/members", headers=_headers(harness, HEAD_ROLL)
    )

    assert response.status == 403


# ---------------------------------------------------------------------------
# CR3 - GET /team/{person_id}/tasks (owner change request 2026-12-13)
# ---------------------------------------------------------------------------

from backend import approvals, tasks  # noqa: E402

AH_VERT2_ID = 12
VOLUNTEER_VERT2_ID = 13


def _seed_cr3(harness: ApiHarness) -> None:
    add_person(
        harness.database,
        person_id=AH_VERT2_ID,
        name="AH Three",
        role="AH",
        roll_number="R-AH3",
        discord_id="100000000000000012",
        vertical_id=2,
    )
    add_person(
        harness.database,
        person_id=VOLUNTEER_VERT2_ID,
        name="Volunteer Five",
        role="Volunteer",
        roll_number="R-VOL5",
        discord_id="100000000000000013",
        vertical_id=2,
        reports_to=AH_VERT2_ID,
    )


def _task_body(
    *,
    source_vertical_id: int = 1,
    task_type: str = "INTERNAL",
    assignee_person_ids: tuple[int, ...] = (4,),
    responsible_vertical_id: int | None = None,
    description: str = "Arrange the generator",
) -> dict[str, object]:
    body: dict[str, object] = {
        "source_vertical_id": source_vertical_id,
        "task_type": task_type,
        "assignment_mode": "EXPLICIT",
        "description": description,
        "assignee_person_ids": list(assignee_person_ids),
    }
    if responsible_vertical_id is not None:
        body["responsible_vertical_id"] = responsible_vertical_id
    return body


def _create_task(
    harness: ApiHarness, roll: str, body: dict[str, object]
) -> int:
    response = harness.call(
        "POST",
        "/tasks",
        headers=_headers(harness, roll),
        json_body=body,
    )
    assert response.status == 201, response.body
    return int(response.json()["task"]["id"])


def _person_tasks(harness: ApiHarness, roll: str, person_id: int) -> object:
    return harness.call(
        "GET",
        f"/team/{person_id}/tasks",
        headers=_headers(harness, roll),
    )


def test_cr3_head_reads_an_ahs_current_tasks(harness: ApiHarness) -> None:
    _seed_cr3(harness)
    created = _create_task(harness, HEAD_ROLL, _task_body(assignee_person_ids=(9,)))

    response = _person_tasks(harness, HEAD_ROLL, 9)

    assert response.status == 200, response.body
    payload = response.json()
    assert payload["person_id"] == 9
    assert [item["id"] for item in payload["tasks"]] == [created]
    item = payload["tasks"][0]
    assert set(item) == {
        "id",
        "description",
        "status",
        "vertical",
        "task_state",
        "assignment_status",
    }
    assert item["description"] == "Arrange the generator"
    assert item["status"] == "NOT_REQUIRED"
    assert item["vertical"] == {"id": 1, "name": "Logistics"}
    assert item["task_state"] == "NOT_STARTED"
    assert item["assignment_status"] == "AWAITING"


def test_cr3_ah_reads_own_volunteers_tasks(harness: ApiHarness) -> None:
    assigned = _create_task(
        harness, HEAD_ROLL, _task_body(assignee_person_ids=(4,))
    )

    response = _person_tasks(harness, AH_ROLL, 4)

    assert response.status == 200, response.body
    assert [item["id"] for item in response.json()["tasks"]] == [assigned]


def test_cr3_head_reads_a_volunteer_under_a_scoped_ah(harness: ApiHarness) -> None:
    _seed_cr3(harness)
    assigned = _create_task(
        harness, AH_ROLL, _task_body(assignee_person_ids=(4,))
    )

    response = _person_tasks(harness, HEAD_ROLL, 4)

    assert response.status == 200, response.body
    assert [item["id"] for item in response.json()["tasks"]] == [assigned]


def test_cr3_excludes_completed_cancelled_and_denied_tasks(
    harness: ApiHarness,
) -> None:
    _seed_cr3(harness)
    connection = connect(harness.database)
    try:
        completed = _create_task(
            harness, HEAD_ROLL, _task_body(assignee_person_ids=(4,))
        )
        tasks.set_agreement(connection, completed, 4, 4, "ACCEPTED")
        tasks.update_work_status(connection, completed, 4, "IN_PROGRESS")
        tasks.update_work_status(connection, completed, 4, "COMPLETED")

        cancelled = _create_task(
            harness, HEAD_ROLL, _task_body(assignee_person_ids=(4,))
        )
        tasks.cancel_task(connection, cancelled, 2, "No longer needed")

        denied = _create_task(
            harness,
            AH_ROLL,
            _task_body(
                task_type="CROSS_VERTICAL",
                assignee_person_ids=(AH_VERT2_ID,),
                responsible_vertical_id=2,
            ),
        )
        request_id = int(
            connection.execute(
                "SELECT id FROM approval_request WHERE task_id = ?", (denied,)
            ).fetchone()["id"]
        )
        approvals.decide_request(
            connection, request_id, actor_person_id=8, decision="DENIED"
        )
    finally:
        connection.close()

    volunteer = _person_tasks(harness, AH_ROLL, 4)
    ah = _person_tasks(harness, HEAD_ROLL, 3)

    assert volunteer.status == 200, volunteer.body
    assert volunteer.json()["tasks"] == []
    assert ah.status == 200, ah.body
    assert denied not in {item["id"] for item in ah.json()["tasks"]}


def test_cr3_filters_tasks_outside_the_viewers_verticals(
    harness: ApiHarness,
) -> None:
    _seed_cr3(harness)
    visible = _create_task(
        harness, HEAD_ROLL, _task_body(assignee_person_ids=(4,))
    )
    hidden = _create_task(
        harness,
        HEAD2_ROLL,
        _task_body(
            source_vertical_id=2,
            assignee_person_ids=(VOLUNTEER_VERT2_ID,),
            description="Decor-only work",
        ),
    )

    # OD-F-1: My Team is scoped to the vertical, so Head 1 cannot view a
    # volunteer who belongs only to vertical 2 (403 FORBIDDEN).
    response = _person_tasks(harness, HEAD_ROLL, VOLUNTEER_VERT2_ID)

    assert response.status == 403, response.body

    # Head 2 (vertical 2) sees only the vertical 2 task, never vertical 1's.
    head2_response = _person_tasks(harness, HEAD2_ROLL, VOLUNTEER_VERT2_ID)
    assert head2_response.status == 200, head2_response.body
    ids = {item["id"] for item in head2_response.json()["tasks"]}
    assert hidden in ids
    assert visible not in ids


def test_cr3_out_of_scope_people_are_refused_and_recorded(
    harness: ApiHarness,
) -> None:
    _seed_cr3(harness)

    head_other = _person_tasks(harness, HEAD2_ROLL, 3)
    ah_other_volunteer = _person_tasks(harness, AH_ROLL, 11)

    assert head_other.status == 403
    assert ah_other_volunteer.status == 403
    assert _denials(harness) == [
        "TEAM_PERSON_TASKS_READ",
        "TEAM_PERSON_TASKS_READ",
    ]


@pytest.mark.parametrize(
    "roll",
    [VOLUNTEER_ROLL, ADMIN_ROLL],
)
def test_cr3_volunteer_and_admin_are_refused(
    harness: ApiHarness, roll: str
) -> None:
    response = _person_tasks(harness, roll, 4)
    assert response.status == 403
    assert _denials(harness) == ["TEAM_PERSON_TASKS_READ"]


def test_fc_and_fco_can_inspect_the_same_volunteer(harness: ApiHarness) -> None:
    connection = connect(harness.database)
    try:
        with connection:
            for person_id, role in ((50, "FC"), (51, "FCO")):
                connection.execute(
                    "INSERT INTO person"
                    " (id, name, discord_user_id, phone, role, active, roll_number)"
                    " VALUES (?, ?, ?, ?, ?, 1, ?)",
                    (
                        person_id,
                        role,
                        f"user-{person_id}",
                        f"ph-{person_id}",
                        role,
                        f"R-{role}",
                    ),
                )
    finally:
        connection.close()

    fc = _person_tasks(harness, "R-FC", 4)
    fco = _person_tasks(harness, "R-FCO", 4)

    assert fc.status == fco.status == 200
    assert fc.json() == fco.json() == {"person_id": 4, "tasks": []}
    assert _denials(harness) == []


def test_cr3_route_is_a_non_matrix_operation(harness: ApiHarness) -> None:
    from backend.api.matrix import NON_MATRIX_ROUTE_OPERATIONS, OPERATIONS, ROUTE_OPERATIONS

    assert ROUTE_OPERATIONS[("GET", "/team/{person_id}/tasks")] is not None
    name = ROUTE_OPERATIONS[("GET", "/team/{person_id}/tasks")]
    assert name == "TEAM_PERSON_TASKS_READ"
    assert name in NON_MATRIX_ROUTE_OPERATIONS
    assert OPERATIONS[name].allowed_roles == frozenset({"FC", "FCO", "Head", "AH"})


def test_head_team_and_ah_tasks_payloads_contain_no_volunteer_data(
    harness: ApiHarness,
) -> None:
    _create_task(
        harness,
        HEAD_ROLL,
        _task_body(description="Check stage rig", assignee_person_ids=(3, 4)),
    )

    head_headers = _headers(harness, HEAD_ROLL)
    ah_list = harness.call("GET", "/team", headers=head_headers)
    assert ah_list.status == 200
    assert "Volunteer" not in str(ah_list.json())
    for item in ah_list.json()["members"]:
        assert item["role"] == "AH"
        assert set(item) == {"person_id", "name", "role", "google_display_name", "phone"}

    ah_tasks = harness.call("GET", "/team/3/tasks", headers=head_headers)
    assert ah_tasks.status == 200
    tasks = ah_tasks.json()["tasks"]
    assert len(tasks) == 1
    assert set(tasks[0]) == {
        "id",
        "description",
        "status",
        "vertical",
        "task_state",
        "assignment_status",
    }
    assert "Volunteer" not in str(ah_tasks.json())
    assert "assignees" not in tasks[0]
    assert "volunteers" not in tasks[0]
