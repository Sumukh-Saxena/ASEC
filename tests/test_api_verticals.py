"""The signed-in vertical picker endpoint (Sprint 2 S3)."""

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
    build_harness,
)


@pytest.fixture()
def harness(tmp_path: Path) -> ApiHarness:
    return build_harness(tmp_path)


@pytest.mark.parametrize(
    "roll_number",
    [ADMIN_ROLL, HEAD_ROLL, AH_ROLL, VOLUNTEER_ROLL],
    ids=["Admin", "Head", "AH", "Volunteer"],
)
def test_every_signed_in_role_gets_only_seeded_vertical_ids_and_names(
    harness: ApiHarness, roll_number: str
) -> None:
    response = harness.call(
        "GET",
        "/verticals",
        headers={"authorization": f"Bearer {harness.sign_in(roll_number)}"},
    )

    assert response.status == 200
    body = response.json()
    assert body == {
        "verticals": [
            {"id": 1, "name": "Logistics"},
            {"id": 2, "name": "Decor"},
        ]
    }
    assert set(body) == {"verticals"}
    assert all(set(vertical) == {"id", "name"} for vertical in body["verticals"])


def test_vertical_list_requires_authentication(harness: ApiHarness) -> None:
    response = harness.call("GET", "/verticals")

    assert response.status == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"
