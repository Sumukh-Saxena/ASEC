"""S6 public notice and authenticated append-only consent API."""

from __future__ import annotations

import hashlib
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from backend.config import Config  # noqa: E402
from tests.api_fixtures import (  # noqa: E402
    ADMIN_ROLL,
    VOLUNTEER_ROLL,
    ApiHarness,
    ApiResponse,
    build_app,
    build_harness,
)

NOTICE_VERSION = "notice-2026-01"
NOTICE_TEXT = "LEGAL REVIEW REQUIRED\r\nPrivacy notice test line.\r\n"


def _headers(harness: ApiHarness, roll: str = VOLUNTEER_ROLL) -> dict[str, str]:
    return {"authorization": f"Bearer {harness.sign_in(roll)}"}


def _configured_harness(tmp_path: Path, *, version: str = NOTICE_VERSION) -> ApiHarness:
    notice_file = tmp_path / "privacy-notice.txt"
    notice_file.write_bytes(NOTICE_TEXT.encode("utf-8"))
    return build_harness(
        tmp_path,
        config=Config(
            {
                "PRIVACY_NOTICE_VERSION": version,
                "PRIVACY_NOTICE_FILE": str(notice_file),
            }
        ),
    )


def test_newer_notice_requires_a_fresh_consent_and_keeps_the_previous_record(
    tmp_path: Path,
) -> None:
    first = _configured_harness(tmp_path, version="notice-v1")
    headers = _headers(first)
    accepted = first.call(
        "POST",
        "/me/consent",
        headers=headers,
        json_body={"notice_version": "notice-v1"},
    )
    assert accepted.status == 201

    second_notice = tmp_path / "privacy-notice-v2.txt"
    second_notice.write_text("Reviewed next version.\n", encoding="utf-8")
    second_app = build_app(
        first.database,
        clock=first.clock,
        sender=first.sender,
        config=Config(
            {
                "PRIVACY_NOTICE_VERSION": "notice-v2",
                "PRIVACY_NOTICE_FILE": str(second_notice),
            }
        ),
    )
    # Rebuild the harness app at the newer configured notice version.
    first.app = second_app
    status = first.call("GET", "/me/consent", headers=headers)

    assert status.status == 200
    assert status.json() == {
        "required_version": "notice-v2",
        "accepted_version": "notice-v1",
        "accepted_at": first.clock.value,
    }
    connection = sqlite3.connect(first.database)
    try:
        assert connection.execute("SELECT COUNT(*) FROM consent_record").fetchone()[0] == 1
    finally:
        connection.close()


def test_privacy_notice_is_public_and_serves_the_exact_configured_text(
    tmp_path: Path,
) -> None:
    harness = _configured_harness(tmp_path)

    response = harness.call("GET", "/privacy-notice")

    assert response.status == 200
    assert response.json() == {"version": NOTICE_VERSION, "text": NOTICE_TEXT}


def test_consent_status_acceptance_and_repeat_return_the_append_only_record(
    tmp_path: Path,
) -> None:
    harness = _configured_harness(tmp_path)
    headers = _headers(harness)

    initial = harness.call("GET", "/me/consent", headers=headers)
    assert initial.status == 200
    assert initial.json() == {
        "required_version": NOTICE_VERSION,
        "accepted_version": None,
        "accepted_at": None,
    }
    assert harness.call("GET", "/me", headers=headers).status == 200
    assert harness.call(
        "POST", "/auth/otp", json_body={"roll_number": VOLUNTEER_ROLL}
    ).status == 202

    accepted = harness.call(
        "POST",
        "/me/consent",
        headers=headers,
        json_body={"notice_version": NOTICE_VERSION},
    )
    assert accepted.status == 201
    record = accepted.json()
    assert record["accepted_version"] == NOTICE_VERSION
    assert record["accepted_at"] == harness.clock.value

    connection = sqlite3.connect(harness.database)
    try:
        row = connection.execute(
            "SELECT person_id, notice_version, accepted_at, text_sha256"
            " FROM consent_record"
        ).fetchone()
        assert row == (
            4,
            NOTICE_VERSION,
            harness.clock.value,
            hashlib.sha256(NOTICE_TEXT.encode("utf-8")).hexdigest(),
        )
    finally:
        connection.close()

    harness.clock.advance(60)
    repeated = harness.call(
        "POST",
        "/me/consent",
        headers=headers,
        json_body={"notice_version": NOTICE_VERSION},
    )
    assert repeated.status == 200
    assert repeated.json() == record

    connection = sqlite3.connect(harness.database)
    try:
        assert connection.execute("SELECT COUNT(*) FROM consent_record").fetchone()[0] == 1
    finally:
        connection.close()


def test_stale_notice_version_conflicts_and_records_nothing(tmp_path: Path) -> None:
    harness = _configured_harness(tmp_path)
    response = harness.call(
        "POST",
        "/me/consent",
        headers=_headers(harness),
        json_body={"notice_version": "notice-old"},
    )

    assert response.status == 409
    assert response.json()["error"]["code"] == "CONFLICT"
    connection = sqlite3.connect(harness.database)
    try:
        assert connection.execute("SELECT COUNT(*) FROM consent_record").fetchone()[0] == 0
    finally:
        connection.close()


def test_simultaneous_same_version_acceptances_create_one_record(
    tmp_path: Path,
) -> None:
    harness = _configured_harness(tmp_path)
    headers = _headers(harness)

    def accept() -> ApiResponse:
        return harness.call(
            "POST",
            "/me/consent",
            headers=headers,
            json_body={"notice_version": NOTICE_VERSION},
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = list(executor.map(lambda _index: accept(), range(2)))

    assert sorted(response.status for response in responses) == [200, 201]
    assert responses[0].json() == responses[1].json()
    connection = sqlite3.connect(harness.database)
    try:
        assert connection.execute("SELECT COUNT(*) FROM consent_record").fetchone()[0] == 1
    finally:
        connection.close()


def test_consent_is_self_only_and_body_cannot_choose_another_person(
    tmp_path: Path,
) -> None:
    harness = _configured_harness(tmp_path)
    response = harness.call(
        "POST",
        "/me/consent",
        headers=_headers(harness),
        json_body={"notice_version": NOTICE_VERSION, "person_id": 1},
    )

    assert response.status == 422
    assert response.json()["error"]["code"] == "INVALID_REQUEST"
    connection = sqlite3.connect(harness.database)
    try:
        assert connection.execute("SELECT COUNT(*) FROM consent_record").fetchone()[0] == 0
    finally:
        connection.close()


def test_each_signed_in_person_reads_only_their_own_consent(
    tmp_path: Path,
) -> None:
    harness = _configured_harness(tmp_path)
    for roll in (VOLUNTEER_ROLL, ADMIN_ROLL):
        response = harness.call("GET", "/me/consent", headers=_headers(harness, roll))
        assert response.status == 200
        assert response.json() == {
            "required_version": NOTICE_VERSION,
            "accepted_version": None,
            "accepted_at": None,
        }


@pytest.mark.parametrize(
    "values",
    [
        {},
        {"PRIVACY_NOTICE_VERSION": NOTICE_VERSION},
        {"PRIVACY_NOTICE_FILE": "unused.txt"},
    ],
)
def test_missing_notice_configuration_is_not_configured_and_does_not_gate_routes(
    tmp_path: Path, values: dict[str, str]
) -> None:
    harness = build_harness(tmp_path, config=Config(values))

    assert harness.call("GET", "/privacy-notice").status == 404
    headers = _headers(harness)
    status = harness.call("GET", "/me/consent", headers=headers)
    assert status.status == 200
    assert status.json() == {
        "required_version": None,
        "accepted_version": None,
        "accepted_at": None,
    }
    assert harness.call(
        "POST",
        "/me/consent",
        headers=headers,
        json_body={"notice_version": NOTICE_VERSION},
    ).status == 404
    assert harness.call("GET", "/me", headers=headers).status == 200


def test_unconfigured_status_is_all_null_even_if_an_older_record_exists(
    tmp_path: Path,
) -> None:
    configured = _configured_harness(tmp_path)
    headers = _headers(configured)
    accepted = configured.call(
        "POST",
        "/me/consent",
        headers=headers,
        json_body={"notice_version": NOTICE_VERSION},
    )
    assert accepted.status == 201

    configured.app = build_app(
        configured.database,
        clock=configured.clock,
        sender=configured.sender,
        config=Config({}),
    )
    status = configured.call("GET", "/me/consent", headers=headers)

    assert status.status == 200
    assert status.json() == {
        "required_version": None,
        "accepted_version": None,
        "accepted_at": None,
    }


def test_consent_routes_require_authentication_except_public_notice(
    tmp_path: Path,
) -> None:
    harness = _configured_harness(tmp_path)

    assert harness.call("GET", "/privacy-notice").status == 200
    for method, body in (("GET", None), ("POST", {"notice_version": NOTICE_VERSION})):
        response = harness.call(method, "/me/consent", json_body=body)
        assert response.status == 401
        assert response.json()["error"]["code"] == "UNAUTHENTICATED"
