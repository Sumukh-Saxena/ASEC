"""Google sign-in maps normalized account emails to roster roll numbers."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from tests.api_fixtures import (  # noqa: E402
    UNKNOWN_ROLL,
    build_harness,
)


def test_sign_in_is_trimmed_and_case_insensitive(tmp_path: Path) -> None:
    harness = build_harness(tmp_path)

    signed_in = harness.google_sign_in("  r-voL  ")
    assert signed_in.status == 200
    token = str(signed_in.json()["token"])
    me = harness.me(token)
    assert me.status == 200
    assert me.json()["person"]["id"] == 4
    assert me.json()["person"]["role"] == "Volunteer"


def test_unknown_google_identity_gets_the_approved_guidance(
    tmp_path: Path,
) -> None:
    harness = build_harness(tmp_path)

    response = harness.google_sign_in(f"  {UNKNOWN_ROLL.lower()}  ")

    assert response.status == 403
    assert response.json()["error"]["code"] == "UNKNOWN_PERSON"
    assert response.json()["error"]["message"] == "Ask your AH to add you"
    assert harness.sender.sent == ()
