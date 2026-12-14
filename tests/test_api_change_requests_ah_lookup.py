"""CR1/CR2 selection helper: active AHs of one vertical (2026-12-13).

The manual creation and proposal-review flows need the creator to choose an AH
of the responsible vertical. This route is a non-matrix read with an explicit
role set (Head, AH) and returns only id and name for active AHs.
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from tests.api_fixtures import (  # noqa: E402
    ADMIN_ROLL,
    AH_ROLL,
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
    add_person(
        built.database,
        person_id=12,
        name="AH Three",
        role="AH",
        roll_number="R-AH3",
        discord_id="100000000000000012",
        vertical_id=2,
    )
    add_person(
        built.database,
        person_id=13,
        name="Inactive AH",
        role="AH",
        roll_number="R-AHINACT",
        discord_id="100000000000000013",
        vertical_id=2,
        active=0,
    )
    return built


def _headers(harness: ApiHarness, roll: str) -> dict[str, str]:
    return {"authorization": f"Bearer {harness.sign_in(roll)}"}


def _denials(harness: ApiHarness) -> list[str]:
    return [
        str(row["operation"])
        for row in query(
            harness.database, "SELECT operation FROM authorization_denial ORDER BY id"
        )
    ]


def test_head_and_ah_list_active_ahs_of_the_selected_vertical(
    harness: ApiHarness,
) -> None:
    for roll in (HEAD_ROLL, AH_ROLL):
        response = harness.call(
            "GET", "/verticals/2/ahs", headers=_headers(harness, roll)
        )
        assert response.status == 200, response.body
        assert response.json()["ahs"] == [{"person_id": 12, "name": "AH Three"}]


def test_unknown_vertical_is_not_found(harness: ApiHarness) -> None:
    response = harness.call(
        "GET", "/verticals/99/ahs", headers=_headers(harness, HEAD_ROLL)
    )
    assert response.status == 404


@pytest.mark.parametrize("roll", [VOLUNTEER_ROLL, ADMIN_ROLL])
def test_other_roles_are_refused(harness: ApiHarness, roll: str) -> None:
    response = harness.call(
        "GET", "/verticals/1/ahs", headers=_headers(harness, roll)
    )
    assert response.status == 403
    assert _denials(harness) == ["VERTICAL_AH_LIST"]


def test_fc_and_fco_are_refused(harness: ApiHarness) -> None:
    connection = None
    try:
        from backend.db.connection import connect

        connection = connect(harness.database)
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
        if connection is not None:
            connection.close()

    for roll in ("R-FC", "R-FCO"):
        response = harness.call(
            "GET", "/verticals/1/ahs", headers=_headers(harness, roll)
        )
        assert response.status == 403
    assert _denials(harness) == ["VERTICAL_AH_LIST", "VERTICAL_AH_LIST"]
