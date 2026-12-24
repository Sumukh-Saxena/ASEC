"""Targeted FC/FCO announcements, audience feeds and sender history (S3)."""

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
    build_harness,
    count,
    query,
    seed_world,
)

FC_ID = 20
FCO_ID = 21
FC2_ID = 22
FC_ROLL = "R-FC"
FCO_ROLL = "R-FCO"
FC2_ROLL = "R-FC2"


def _global_person(harness: ApiHarness, person_id: int, role: str, roll: str) -> None:
    connection = connect(harness.database)
    try:
        connection.execute(
            "INSERT INTO person (id, name, discord_user_id, phone, role,"
            " active, roll_number) VALUES (?, ?, ?, ?, ?, 1, ?)",
            (person_id, f"{role} Sender", f"user-{person_id}", f"phone-{person_id}", role, roll),
        )
        connection.commit()
    finally:
        connection.close()


def _harness(tmp_path: Path) -> ApiHarness:
    harness = build_harness(tmp_path)
    seed_world(harness.database)
    _global_person(harness, FC_ID, "FC", FC_ROLL)
    _global_person(harness, FCO_ID, "FCO", FCO_ROLL)
    _global_person(harness, FC2_ID, "FC", FC2_ROLL)
    # An AH may belong to both verticals. The shared AH must receive one
    # notification even when both selected verticals contain them (OD-F-1).
    connection = connect(harness.database)
    try:
        connection.execute(
            "INSERT INTO person (id, name, discord_user_id, phone, role,"
            " active, roll_number) VALUES (?, ?, ?, ?, ?, 1, ?)",
            (23, "Head Two", "user-23", "phone-23", "Head", "R-HEADTWO"),
        )
        connection.execute(
            "INSERT INTO person_vertical (person_id, vertical_id, reports_to)"
            " VALUES (23, 2, NULL)"
        )
        connection.execute(
            "INSERT INTO person_vertical (person_id, vertical_id, reports_to)"
            " VALUES (3, 2, 23)"
        )
        connection.commit()
    finally:
        connection.close()
    return harness


def _headers(harness: ApiHarness, roll: str) -> dict[str, str]:
    return {"authorization": f"Bearer {harness.sign_in(roll)}"}


def _publish(
    harness: ApiHarness,
    roll: str,
    *,
    content: str = "Festival gate opens at 9",
    vertical_ids: list[int] | None = None,
    all_verticals: bool = False,
    key: str | None = None,
):
    body: dict[str, object] = {"content": content, "all_verticals": all_verticals}
    if vertical_ids is not None:
        body["vertical_ids"] = vertical_ids
    headers = _headers(harness, roll)
    if key is not None:
        headers["Idempotency-Key"] = key
    return harness.call("POST", "/festival-announcements", headers=headers, json_body=body)


def test_fc_and_fco_publish_single_and_multiple_vertical_announcements(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    one = _publish(harness, FC_ROLL, vertical_ids=[1])
    several = _publish(harness, FCO_ROLL, vertical_ids=[1, 2], content="Updated gate time")
    assert one.status == 201, one.body
    assert several.status == 201, several.body
    assert one.json()["announcement"]["vertical_ids"] == [1]
    assert several.json()["announcement"]["vertical_ids"] == [1, 2]
    assert count(harness.database, "announcement") == 2
    assert count(harness.database, "announcement_audience_vertical") == 3


def test_all_vertical_audience_is_a_publication_time_snapshot(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    published = _publish(harness, FC_ROLL, all_verticals=True)
    assert published.status == 201, published.body
    announcement_id = published.json()["announcement"]["id"]
    assert published.json()["announcement"]["vertical_ids"] == [1, 2]

    connection = connect(harness.database)
    try:
        connection.execute("INSERT INTO vertical (id, name) VALUES (3, 'Later')")
        connection.commit()
    finally:
        connection.close()
    rows = query(
        harness.database,
        "SELECT vertical_id FROM announcement_audience_vertical"
        " WHERE announcement_id = ? ORDER BY vertical_id",
        (announcement_id,),
    )
    assert [row["vertical_id"] for row in rows] == [1, 2]


def test_audience_feed_is_membership_scoped_and_sender_list_is_private(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    first = _publish(harness, FC_ROLL, vertical_ids=[1]).json()["announcement"]
    second = _publish(
        harness, FCO_ROLL, vertical_ids=[2], content="Design tent update"
    ).json()["announcement"]
    other = _publish(
        harness, FC2_ROLL, vertical_ids=[1], content="Second FC only"
    ).json()["announcement"]

    logistics_feed = harness.call(
        "GET", "/festival-announcements/feed",
        headers=_headers(harness, VOLUNTEER_ROLL),
    )
    assert logistics_feed.status == 200, logistics_feed.body
    assert [item["id"] for item in logistics_feed.json()["announcements"]] == [
        first["id"], other["id"]
    ]
    assert b"Design tent update" not in logistics_feed.body
    second_vertical_feed = harness.call(
        "GET", "/festival-announcements/feed", headers=_headers(harness, ADMIN_ROLL)
    )
    assert [item["id"] for item in second_vertical_feed.json()["announcements"]] == [second["id"]]
    global_feed = harness.call(
        "GET", "/festival-announcements/feed", headers=_headers(harness, FCO_ROLL)
    )
    assert global_feed.json()["announcements"] == []

    sent = harness.call("GET", "/festival-announcements/sent", headers=_headers(harness, FC_ROLL))
    assert [item["id"] for item in sent.json()["announcements"]] == [first["id"]]
    fco_sent = harness.call(
        "GET", "/festival-announcements/sent", headers=_headers(harness, FCO_ROLL)
    )
    assert [item["id"] for item in fco_sent.json()["announcements"]] == [second["id"]]


@pytest.mark.parametrize("roll", [ADMIN_ROLL, HEAD_ROLL, AH_ROLL, VOLUNTEER_ROLL])
def test_only_fc_fco_can_publish_or_read_sent_announcements(
    tmp_path: Path, roll: str
) -> None:
    harness = _harness(tmp_path)
    assert _publish(harness, roll, vertical_ids=[1]).status == 403
    assert harness.call(
        "GET", "/festival-announcements/sent", headers=_headers(harness, roll)
    ).status == 403


@pytest.mark.parametrize(
    "body",
    [
        {"content": "x", "vertical_ids": [], "all_verticals": False},
        {"content": "x", "vertical_ids": [1], "all_verticals": True},
        {"content": "x", "vertical_ids": [999], "all_verticals": False},
        {"content": " ", "vertical_ids": [1], "all_verticals": False},
    ],
)
def test_invalid_festival_announcement_inputs_are_rejected(
    tmp_path: Path, body: dict[str, object]
) -> None:
    harness = _harness(tmp_path)
    response = harness.call(
        "POST", "/festival-announcements", headers=_headers(harness, FC_ROLL), json_body=body
    )
    assert response.status in {400, 422}
    assert count(harness.database, "announcement") == 0


def test_fanout_is_distinct_per_active_member_and_retry_safe(tmp_path: Path) -> None:
    harness = _harness(tmp_path)
    response = _publish(
        harness, FC_ROLL, vertical_ids=[1, 2], key="festival-announcement-key-0001"
    )
    assert response.status == 201, response.body
    announcement_id = response.json()["announcement"]["id"]
    retry = _publish(
        harness, FC_ROLL, vertical_ids=[1, 2], key="festival-announcement-key-0001"
    )
    assert retry.status == 201
    assert retry.body == response.body
    # Persons 1-4 are active members of vertical 1. AH 3 is also in
    # vertical 2, which has two active members, so recipient IDs are unique
    # and the shared AH occurs once.
    notifications = query(
        harness.database,
        "SELECT recipient_person_id, announcement_id FROM notification"
        " WHERE announcement_id = ? ORDER BY recipient_person_id",
        (announcement_id,),
    )
    ids = [row["recipient_person_id"] for row in notifications]
    assert len(ids) == len(set(ids))
    assert ids.count(3) == 1
    assert all(row["announcement_id"] == announcement_id for row in notifications)
    assert count(harness.database, "notification") == len(ids)
