"""The caller's direct manager and its contact visibility (owner decision 2026-12-05).

``GET /me/manager`` is role-agnostic: it returns the person named by
``person.reports_to`` and nothing above that row. The manager is emitted only
while active; otherwise the response is ``{"manager": null}``. NFR-SEC-03
exception (d) lets any signed-in person see their own direct manager's contact
details even when the hierarchy predicate would hide them.

The service shapes are pinned here and in :mod:`tests.test_api_visibility`;
no existing response shape changes.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from backend import visibility  # noqa: E402
from backend.auth import AuthenticatedPerson  # noqa: E402
from backend.db.connection import connect  # noqa: E402
from tests.api_fixtures import (  # noqa: E402
    ADMIN_ROLL,
    AH_ROLL,
    HEAD2_ROLL,
    HEAD_ROLL,
    VOL4_ROLL,
    VOLUNTEER_ROLL,
    ApiHarness,
    build_harness,
    seed_team,
    seed_world,
)

ALL_FIELDS = {"id", "name", "role", "vertical_ids", "phone"}


@pytest.fixture()
def harness(tmp_path: Path) -> ApiHarness:
    built = build_harness(tmp_path)
    seed_world(built.database)
    seed_team(built.database)
    return built


def _headers(harness: ApiHarness, roll: str) -> dict[str, str]:
    return {"authorization": f"Bearer {harness.sign_in(roll)}"}


def _actor(person_id: int, role: str, vertical_ids: tuple[int, ...]) -> AuthenticatedPerson:
    return AuthenticatedPerson(
        person_id=person_id, role=role, vertical_ids=vertical_ids
    )


# ---------------------------------------------------------------------------
# Visibility exception (d)
# ---------------------------------------------------------------------------


def test_direct_manager_reads_only_the_immediate_reports_to_row(
    harness: ApiHarness,
) -> None:
    connection = connect(harness.database)
    try:
        assert visibility.direct_manager(connection, 4) == 3
        assert visibility.direct_manager(connection, 3) == 2
        assert visibility.direct_manager(connection, 2) is None
        assert visibility.direct_manager(connection, 999) is None
    finally:
        connection.close()


def test_exception_d_shows_a_managers_contact_details_but_does_not_change_the_hierarchy(
    harness: ApiHarness,
) -> None:
    """AH One's direct manager is the Head above, whom the hierarchy hides."""
    assert visibility.MANAGER_CONTACT_VISIBLE is True
    ah = _actor(3, "AH", (1,))
    connection = connect(harness.database)
    try:
        assert not visibility.can_view_person(connection, ah, 2)
        assert visibility.visible_fields(connection, ah, 2) == visibility.ALL_FIELDS
    finally:
        connection.close()


def test_exception_d_does_not_reach_the_managers_manager(
    harness: ApiHarness,
) -> None:
    """Volunteer One's manager is AH One; the Head above stays hidden."""
    volunteer = _actor(4, "Volunteer", (1,))
    connection = connect(harness.database)
    try:
        assert not visibility.can_view_person(connection, volunteer, 2)
        assert (
            visibility.visible_fields(connection, volunteer, 2)
            == visibility.BASE_FIELDS
        )
    finally:
        connection.close()


# ---------------------------------------------------------------------------
# GET /me/manager
# ---------------------------------------------------------------------------


def test_every_role_may_read_its_own_manager(harness: ApiHarness) -> None:
    for roll in (ADMIN_ROLL, HEAD_ROLL, AH_ROLL, VOLUNTEER_ROLL):
        response = harness.call("GET", "/me/manager", headers=_headers(harness, roll))
        assert response.status == 200, (roll, response.body)


def test_a_volunteer_sees_the_reporting_ah_with_contact_details(
    harness: ApiHarness,
) -> None:
    body = harness.call(
        "GET", "/me/manager", headers=_headers(harness, VOLUNTEER_ROLL)
    ).json()
    assert body == {
        "managers": [
            {
                "vertical_id": 1,
                "vertical_name": "Logistics",
                "manager": {
                    "id": 3,
                    "name": "AH One",
                    "role": "AH",
                    "vertical_ids": [1],
                    "phone": "ph-3",
                },
            }
        ]
    }
    assert set(body["managers"][0]["manager"]) == ALL_FIELDS


def test_an_ah_sees_the_head_above_with_contact_details(
    harness: ApiHarness,
) -> None:
    """Exception (d): the Head is not visible by hierarchy, only as manager."""
    body = harness.call(
        "GET", "/me/manager", headers=_headers(harness, AH_ROLL)
    ).json()
    assert body["managers"] == [
        {
            "vertical_id": 1,
            "vertical_name": "Logistics",
            "manager": {
                "id": 2,
                "name": "Head One",
                "role": "Head",
                "vertical_ids": [1],
                "phone": "ph-2",
            },
        }
    ]


def test_a_second_verticals_volunteer_sees_their_own_ah(
    harness: ApiHarness,
) -> None:
    body = harness.call(
        "GET", "/me/manager", headers=_headers(harness, VOL4_ROLL)
    ).json()
    assert len(body["managers"]) == 1
    manager = body["managers"][0]["manager"]
    assert manager["id"] == 9
    assert manager["name"] == "AH Two"
    assert manager["phone"] == "ph-9"


@pytest.mark.parametrize("roll", [ADMIN_ROLL, HEAD2_ROLL])
def test_a_person_without_a_manager_gets_null(
    harness: ApiHarness, roll: str
) -> None:
    response = harness.call("GET", "/me/manager", headers=_headers(harness, roll))
    assert response.status == 200
    assert response.json() == {
        "managers": [
            {"vertical_id": 2, "vertical_name": "Decor", "manager": None}
        ]
    }


def test_an_inactive_manager_is_not_exposed(harness: ApiHarness) -> None:
    connection = sqlite3.connect(harness.database)
    try:
        connection.execute("UPDATE person SET active = 0 WHERE id = 3")
        connection.commit()
    finally:
        connection.close()

    response = harness.call(
        "GET", "/me/manager", headers=_headers(harness, VOLUNTEER_ROLL)
    )
    assert response.status == 200
    assert response.json() == {
        "managers": [
            {"vertical_id": 1, "vertical_name": "Logistics", "manager": None}
        ]
    }


def test_the_manager_payload_carries_no_task_or_message_content(
    harness: ApiHarness,
) -> None:
    body = harness.call(
        "GET", "/me/manager", headers=_headers(harness, VOLUNTEER_ROLL)
    ).json()
    assert set(body["managers"][0]["manager"]) == ALL_FIELDS
    assert "content" not in body
    assert "primary_message" not in body


def test_me_manager_requires_a_session(harness: ApiHarness) -> None:
    response = harness.call("GET", "/me/manager")
    assert response.status == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"
