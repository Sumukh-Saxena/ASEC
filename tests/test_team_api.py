"""``GET /team`` and ``GET /team/{person_id}/members`` (FR-UI-03/04).

The team view is read-only and hierarchy-based: a Head's first screen lists only
the AHs in their own vertical, and a drill-down into one AH lists that AH's
volunteers. An AH's first screen is their own volunteers. Every refusal is
server-side, recorded through the route gate or the service, and no response
carries phone, email or roll-number data.

Synthetic roster only (``seed_database`` + ``seed_team``).
"""

from __future__ import annotations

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
        assert set(item) == {"person_id", "name", "role"}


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
    """Owner decision 2026-12-11: the AH's reports, not the Head's vertical."""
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
def test_fc_fco_are_denied_by_the_team_service(
    harness: ApiHarness, role: str, person_id: int
) -> None:
    connection = connect(harness.database)
    try:
        connection.execute(
            "INSERT INTO person (id, name, phone, role, active, roll_number)"
            " VALUES (?, ?, ?, ?, 1, ?)",
            (person_id, role, f"ph-{role}", role, f"R-{role}"),
        )
        with pytest.raises(team.TeamAuthorizationError) as caught:
            team.team_overview(connection, actor_person_id=person_id)
        assert caught.value.reason == team.REASON_NOT_VERTICAL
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
