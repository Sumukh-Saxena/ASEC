"""S8 source-address limiter: durable, atomic, bounded and route-specific."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from backend.api.source_rate_limit import consume_source_attempt  # noqa: E402
from backend.config import Config, load_source_rate_limit_settings  # noqa: E402
from backend.db.connection import connect  # noqa: E402
from backend.db.migrations import apply_migrations  # noqa: E402
from tests.api_fixtures import (  # noqa: E402
    UNKNOWN_ROLL,
    VOLUNTEER_ROLL,
    api_config,
    build_app,
    build_harness,
)

TEST_KEY = "synthetic-s8-hmac-key-that-is-not-a-credential"


def _migrated(path: Path) -> None:
    connection = connect(path)
    try:
        apply_migrations(connection)
    finally:
        connection.close()


def test_limits_are_configurable_and_default_to_approved_values() -> None:
    defaults = load_source_rate_limit_settings(Config({"API_RATE_LIMIT_HMAC_KEY": TEST_KEY}))
    assert defaults.verify_limit == 300
    assert defaults.window_seconds == 900
    custom = load_source_rate_limit_settings(
        Config(
            {
                "API_RATE_LIMIT_HMAC_KEY": TEST_KEY,
                "AUTH_VERIFY_SOURCE_LIMIT": "11",
                "AUTH_SOURCE_RATE_WINDOW_SECONDS": "60",
            }
        )
    )
    assert (custom.verify_limit, custom.window_seconds) == (11, 60)


def test_same_address_limit_is_shared_across_google_sign_ins(
    tmp_path: Path,
) -> None:
    harness = build_harness(
        tmp_path, config=api_config({"AUTH_VERIFY_SOURCE_LIMIT": "2"})
    )
    client = ("198.51.100.55", 40000)
    assert harness.google_sign_in(VOLUNTEER_ROLL, client=client).status == 200
    denied_person = harness.google_sign_in(UNKNOWN_ROLL, client=client)
    assert denied_person.status == 403
    assert denied_person.json()["error"]["code"] == "UNKNOWN_PERSON"
    limited = harness.google_sign_in(VOLUNTEER_ROLL, client=client)
    assert limited.status == 429
    assert limited.json()["error"]["code"] == "RATE_LIMITED"
    assert (
        harness.google_sign_in(
            VOLUNTEER_ROLL, client=("198.51.100.56", 40001)
        ).status
        == 200
    )


def test_untrusted_forwarded_headers_cannot_bypass_source_limit(tmp_path: Path) -> None:
    harness = build_harness(
        tmp_path, config=api_config({"AUTH_VERIFY_SOURCE_LIMIT": "1"})
    )
    client = ("198.51.100.60", 40000)
    first = harness.call(
        "POST",
        "/auth/google",
        json_body={"id_token": "synthetic-google:R-VOL"},
        client=client, headers={"x-forwarded-for": "192.0.2.1"},
    )
    second = harness.call(
        "POST",
        "/auth/google",
        json_body={"id_token": "synthetic-google:R-NOBODY"},
        client=client, headers={"x-forwarded-for": "192.0.2.2"},
    )
    assert first.status == 200
    assert second.status == 429


def test_trusted_proxy_uses_validated_forwarded_client_ip(tmp_path: Path) -> None:
    harness = build_harness(
        tmp_path,
        config=api_config(
            {
                "API_TRUSTED_PROXY_CIDRS": "203.0.113.0/24",
                "AUTH_VERIFY_SOURCE_LIMIT": "1",
            }
        ),
    )
    proxy = ("203.0.113.12", 44321)

    def sign_in(forwarded: str) -> object:
        return harness.call(
            "POST",
            "/auth/google",
            json_body={"id_token": "synthetic-google:R-VOL"},
            client=proxy, headers={"x-forwarded-for": forwarded},
        )

    assert sign_in("198.51.100.10").status == 200
    assert sign_in("198.51.100.11").status == 200
    assert sign_in("198.51.100.10").status == 429


def test_bad_forwarded_chain_from_trusted_proxy_is_rejected(
    tmp_path: Path,
) -> None:
    harness = build_harness(
        tmp_path,
        config=api_config({"API_TRUSTED_PROXY_CIDRS": "203.0.113.0/24"}),
    )
    response = harness.call(
        "POST",
        "/auth/google",
        json_body={"id_token": "synthetic-google:R-VOL"},
        client=("203.0.113.12", 44321), headers={"x-forwarded-for": "unknown"},
    )
    assert response.status == 422
    assert response.json()["error"]["code"] == "INVALID_REQUEST"


def test_limiter_database_failure_fails_closed_before_google_sign_in(
    tmp_path: Path,
) -> None:
    harness = build_harness(tmp_path, config=api_config())

    def unavailable():
        raise sqlite3.OperationalError("database unavailable")

    harness.app.state.connection_factory = unavailable
    response = harness.google_sign_in()
    assert response.status == 500
    assert response.json()["error"]["code"] == "INTERNAL_ERROR"
    connection = sqlite3.connect(harness.database)
    try:
        assert connection.execute("SELECT COUNT(*) FROM auth_attempt").fetchone()[0] == 0
    finally:
        connection.close()


def test_verify_limit_returns_existing_429_without_changing_person_limit(
    tmp_path: Path,
) -> None:
    harness = build_harness(
        tmp_path, config=api_config({"AUTH_VERIFY_SOURCE_LIMIT": "2"})
    )
    client = ("198.51.100.57", 40000)
    assert harness.google_sign_in(VOLUNTEER_ROLL, client=client).status == 200
    assert harness.google_sign_in(UNKNOWN_ROLL, client=client).status == 403
    limited = harness.google_sign_in(VOLUNTEER_ROLL, client=client)
    assert limited.status == 429
    assert limited.json()["error"]["code"] == "RATE_LIMITED"


def test_rate_limit_survives_app_rebuild_and_expired_rows_are_cleaned(
    tmp_path: Path,
) -> None:
    config = api_config({"AUTH_VERIFY_SOURCE_LIMIT": "1"})
    harness = build_harness(tmp_path, config=config)
    client = ("2001:db8::9", 40000)
    assert harness.google_sign_in(client=client).status == 200
    # Rebuild the same app over the same persisted database, as a process restart does.
    restarted_app = build_app(
        harness.database,
        clock=harness.clock,
        sender=harness.sender,
        config=config,
    )
    harness.app = restarted_app
    assert harness.google_sign_in(client=client).status == 429
    harness.clock.advance(901)
    assert harness.google_sign_in(client=client).status == 200
    connection = sqlite3.connect(harness.database)
    try:
        assert connection.execute("SELECT count(*) FROM auth_source_attempt").fetchone()[0] == 1
    finally:
        connection.close()


def test_concurrent_consumes_never_exceed_the_configured_threshold(tmp_path: Path) -> None:
    database = tmp_path / "concurrent.db"
    _migrated(database)
    now = "2026-12-10T10:00:00+00:00"

    def consume(_index: int) -> bool:
        connection = connect(database)
        try:
            return consume_source_attempt(
                connection,
                address_hash="a" * 64,
                kind="VERIFY",
                attempted_at=now,
                limit=5,
                window_seconds=900,
            )
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=12) as pool:
        allowed = list(pool.map(consume, range(24)))
    assert sum(allowed) == 5


def test_closed_database_failure_does_not_allow_an_attempt(tmp_path: Path) -> None:
    connection = connect(tmp_path / "failure.db")
    connection.close()
    with pytest.raises(sqlite3.ProgrammingError):
        consume_source_attempt(
            connection,
            address_hash="b" * 64,
            kind="VERIFY",
            attempted_at="2026-12-10T10:00:00+00:00",
            limit=100,
            window_seconds=900,
        )


def test_capacity_bounds_growth_without_deleting_active_records(tmp_path: Path) -> None:
    database = tmp_path / "bounded.db"
    _migrated(database)
    now = "2026-12-10T10:00:00+00:00"

    def consume(key: str, instant: str) -> bool:
        connection = connect(database)
        try:
            return consume_source_attempt(
                connection,
                address_hash=key * 64,
                kind="OTP_REQUEST",
                attempted_at=instant,
                limit=100,
                window_seconds=900,
                max_active_records=1,
            )
        finally:
            connection.close()

    assert consume("c", now)
    assert not consume("d", "2026-12-10T10:14:59+00:00")
    connection = connect(database)
    try:
        active = connection.execute("SELECT count(*) FROM auth_source_attempt").fetchone()[0]
        assert active == 1
    finally:
        connection.close()
    assert not consume("d", "2026-12-10T10:15:00+00:00")
    assert consume("d", "2026-12-10T10:15:01+00:00")
    connection = connect(database)
    try:
        rows = connection.execute(
            "SELECT address_hash, attempted_at FROM auth_source_attempt"
        ).fetchall()
        assert [(row[0], row[1]) for row in rows] == [
            ("d" * 64, "2026-12-10T10:15:01+00:00")
        ]
    finally:
        connection.close()
