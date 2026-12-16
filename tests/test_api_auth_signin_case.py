"""Sign-in accepts trimmed, case-insensitive roster roll numbers (FR-ROS-03)."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from tests.api_fixtures import (  # noqa: E402
    UNKNOWN_ROLL,
    VOLUNTEER_DISCORD,
    build_harness,
)


def test_sign_in_is_trimmed_and_case_insensitive(tmp_path: Path) -> None:
    harness = build_harness(tmp_path)

    accepted = harness.request_code("  r-voL  ")
    assert accepted.status == 202
    assert accepted.json() == {"status": "accepted"}
    assert harness.sender.sent
    assert harness.sender.sent[-1][0] == VOLUNTEER_DISCORD

    verified = harness.verify(harness.last_code(), " R-vOl ")
    assert verified.status == 200
    token = str(verified.json()["token"])
    me = harness.me(token)
    assert me.status == 200
    assert me.json()["person"]["id"] == 4
    assert me.json()["person"]["role"] == "Volunteer"


def test_unknown_roll_request_keeps_the_neutral_202_response(
    tmp_path: Path,
) -> None:
    harness = build_harness(tmp_path)

    accepted = harness.request_code(f"  {UNKNOWN_ROLL.lower()}  ")

    assert accepted.status == 202
    assert accepted.json() == {"status": "accepted"}
    assert harness.sender.sent == ()
