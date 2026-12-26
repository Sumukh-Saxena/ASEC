"""FC/FCO high-level directory reads and auditable AH contact lookups."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from backend.db.connection import connect  # noqa: E402
from tests.api_fixtures import (  # noqa: E402
    ADMIN_ROLL,
    AH_ROLL,
    HEAD_ROLL,
    VOLUNTEER_ROLL,
    ApiHarness,
    add_person,
    assign,
    build_harness,
    make_task,
    seed_world,
)


def _global_role(
    harness: ApiHarness, *, person_id: int, role: str, roll: str
) -> None:
    connection = connect(harness.database)
    try:
        connection.execute(
            "INSERT INTO person (id, name, discord_user_id, phone, role,"
            " active, roll_number)"
            " VALUES (?, ?, ?, ?, ?, 1, ?)",
            (
                person_id,
                role,
                f"1000000000000000{person_id:02d}",
                f"ph-{person_id}",
                role,
                roll,
            ),
        )
        connection.commit()
    finally:
        connection.close()


def _headers(harness: ApiHarness, roll: str) -> dict[str, str]:
    return {"authorization": f"Bearer {harness.sign_in(roll)}"}


def _directory_harness(tmp_path: Path) -> ApiHarness:
    harness = build_harness(tmp_path)
    seed_world(harness.database)
    _global_role(harness, person_id=20, role="FC", roll="R-FC")
    _global_role(harness, person_id=21, role="FCO", roll="R-FCO")
    add_person(
        harness.database,
        person_id=8,
        name="Head Two",
        role="Head",
        roll_number="R-HEAD2",
        discord_id="100000000000000008",
        vertical_id=2,
    )
    add_person(
        harness.database,
        person_id=9,
        name="AH Two",
        role="AH",
        roll_number="R-AH2",
        discord_id="100000000000000009",
        vertical_id=2,
    )
    add_person(
        harness.database,
        person_id=10,
        name="Inactive AH",
        role="AH",
        roll_number="R-AH-INACTIVE",
        discord_id="100000000000000010",
        vertical_id=2,
        active=0,
    )
    task_id = make_task(
        harness.database, description="private task detail", source_vertical_id=1
    )
    assign(harness.database, task_id, 4, work_status="COMPLETED")
    return harness


@pytest.mark.parametrize("role,roll", [("FC", "R-FC"), ("FCO", "R-FCO")])
def test_fc_fco_without_verticals_can_read_high_level_overview_and_heads(
    tmp_path: Path, role: str, roll: str
) -> None:
    harness = _directory_harness(tmp_path)
    headers = _headers(harness, roll)

    overview = harness.call("GET", "/festival/overview", headers=headers)
    assert overview.status == 200, overview.body
    verticals = overview.json()["verticals"]
    assert [row["vertical_id"] for row in verticals] == [1, 2]
    logistics = verticals[0]
    assert logistics["heads"] == [{"person_id": 2, "name": "Head One"}]
    assert logistics["task_progress"] == {
        "total": 1,
        "completed": 1,
        "in_progress": 0,
        "not_started": 0,
    }
    assert "private task detail" not in overview.body.decode()
    assert "assignees" not in logistics

    directory = harness.call("GET", "/festival/heads", headers=headers)
    assert directory.status == 200, directory.body
    heads = directory.json()["heads"]
    assert heads == [
        {
            "person_id": 2,
            "name": "Head One",
            "phone": "ph-2",
            "verticals": [{"vertical_id": 1, "name": "Logistics"}],
        },
        {
            "person_id": 8,
            "name": "Head Two",
            "phone": "ph-8",
            "verticals": [{"vertical_id": 2, "name": "Decor"}],
        },
    ]

    connection = connect(harness.database)
    try:
        assert connection.execute(
            "SELECT COUNT(*) FROM person_vertical WHERE person_id = ?",
            (20 if role == "FC" else 21,),
        ).fetchone()[0] == 0
    finally:
        connection.close()


def test_fco_ah_contact_lookup_is_single_vertical_audited_and_phone_free_in_log(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    harness = _directory_harness(tmp_path)
    headers = _headers(harness, "R-FCO")

    for vertical_id, expected in (
        (1, [{"person_id": 3, "name": "AH One", "phone": "ph-3"}]),
        (2, [{"person_id": 9, "name": "AH Two", "phone": "ph-9"}]),
    ):
        response = harness.call(
            "GET", f"/verticals/{vertical_id}/ah-contacts", headers=headers
        )
        assert response.status == 200, response.body
        assert response.json() == {
            "vertical_id": vertical_id,
            "ah_contacts": expected,
        }

    connection = connect(harness.database)
    try:
        rows = connection.execute(
            "SELECT actor_person_id, vertical_id, looked_up_at"
            " FROM fco_ah_contact_lookup ORDER BY id"
        ).fetchall()
        assert [(row["actor_person_id"], row["vertical_id"]) for row in rows] == [
            (21, 1),
            (21, 2),
        ]
        assert all(row["looked_up_at"] for row in rows)
        columns = {
            str(row["name"])
            for row in connection.execute(
                "PRAGMA table_info(fco_ah_contact_lookup)"
            ).fetchall()
        }
        assert "phone" not in columns
    finally:
        connection.close()
    assert "ph-3" not in caplog.text
    assert "ph-9" not in caplog.text


def test_fc_and_fco_share_scoped_ah_contact_access(
    tmp_path: Path,
) -> None:
    harness = _directory_harness(tmp_path)
    fc = harness.call("GET", "/verticals/2/ah-contacts", headers=_headers(harness, "R-FC"))
    fco = harness.call("GET", "/verticals/2/ah-contacts", headers=_headers(harness, "R-FCO"))
    assert fc.status == fco.status == 200
    assert fc.json() == fco.json()
    for roll in (ADMIN_ROLL, HEAD_ROLL, AH_ROLL, VOLUNTEER_ROLL):
        response = harness.call(
            "GET", "/verticals/2/ah-contacts", headers=_headers(harness, roll)
        )
        assert response.status == 403


def test_fco_ah_contact_route_rejects_missing_or_multiple_vertical_ids(
    tmp_path: Path,
) -> None:
    harness = _directory_harness(tmp_path)
    headers = _headers(harness, "R-FCO")

    missing = harness.call("GET", "/ah-contacts", headers=headers)
    multiple = harness.call(
        "GET", "/verticals/1,2/ah-contacts", headers=headers
    )

    assert missing.status == 404
    assert multiple.status == 422
    connection = connect(harness.database)
    try:
        assert connection.execute(
            "SELECT COUNT(*) FROM fco_ah_contact_lookup"
        ).fetchone()[0] == 0
    finally:
        connection.close()
