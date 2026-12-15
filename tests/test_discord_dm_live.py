"""D1: Discord DM OTP sender hardening against a loopback fake Discord.

Every transport here is a stdlib HTTP server on ``127.0.0.1``; the suite makes
no external network call. Outcomes are the sanitised classes the Admin OTP
read exposes: SENT, DM_CLOSED, USER_NOT_FOUND, RATE_LIMITED, BOT_AUTH_FAILED,
TRANSPORT_ERROR or ``HTTP_<n>``.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import pytest

from backend.config import DISCORD_BOT_TOKEN_KEY, Config
from backend.discord_adapter import UrllibTransport
from backend.notification_delivery import DiscordDmOtpSender
from tests.discord_fake import DiscordLoopback, body_json, json_response

FAKE_BOT_TOKEN = "fake-bot-token-not-real"
FAKE_CODE = "123456"
FAKE_DISCORD_ID = "987654321012345678"
FAKE_CHANNEL_ID = "111222333444555666"

CHANNEL_PATH = "/users/@me/channels"
MESSAGE_PATH = f"/channels/{FAKE_CHANNEL_ID}/messages"


def _config() -> Config:
    return Config({DISCORD_BOT_TOKEN_KEY: FAKE_BOT_TOKEN})


@dataclass
class Sleeps:
    calls: list[float]

    def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)


def _sender(
    loopback: DiscordLoopback,
    *,
    max_wait_seconds: float = 300.0,
    sleeps: Sleeps | None = None,
) -> DiscordDmOtpSender:
    return DiscordDmOtpSender(
        config=_config(),
        transport=UrllibTransport(),
        base_url=loopback.base_url,
        max_wait_seconds=max_wait_seconds,
        sleep=sleeps,
    )


def _channel_ok() -> tuple[int, dict[str, str], bytes]:
    return json_response(200, {"id": FAKE_CHANNEL_ID})


def _message_ok() -> tuple[int, dict[str, str], bytes]:
    return json_response(200, {"id": "777888999000111222"})


def test_sent_opens_the_dm_and_posts_the_code_only_in_the_body() -> None:
    def respond(request: object) -> tuple[int, dict[str, str], bytes]:
        path = request.path
        return _channel_ok() if path == CHANNEL_PATH else _message_ok()

    with DiscordLoopback(respond) as fake:
        outcome = _sender(fake).send(discord_id=FAKE_DISCORD_ID, code=FAKE_CODE)

        assert outcome == "SENT"

    channel, message = fake.snapshot()
    assert channel.path == CHANNEL_PATH
    assert body_json(channel) == {"recipient_id": FAKE_DISCORD_ID}
    assert message.path == MESSAGE_PATH
    assert FAKE_CODE in body_json(message)["content"]


def test_closed_dm_is_classified_as_dm_closed() -> None:
    with DiscordLoopback(
        lambda _request: json_response(403, {"code": 50007, "message": "denied"})
    ) as fake:
        sender = _sender(fake)
        outcome = sender.send(discord_id=FAKE_DISCORD_ID, code=FAKE_CODE)

        assert outcome == "DM_CLOSED"
        assert sender.outcomes == ("DM_CLOSED",)

    assert len(fake.snapshot()) == 1


def test_unknown_user_is_classified_as_user_not_found() -> None:
    with DiscordLoopback(
        lambda _request: json_response(404, {"code": 10013, "message": "unknown"})
    ) as fake:
        outcome = _sender(fake).send(discord_id=FAKE_DISCORD_ID, code=FAKE_CODE)

    assert outcome == "USER_NOT_FOUND"


@pytest.mark.parametrize("status", [401, 403])
def test_bot_auth_failure_is_classified_without_the_provider_body(status: int) -> None:
    with DiscordLoopback(
        lambda _request: json_response(
            status, {"code": 0, "message": f"leak {FAKE_BOT_TOKEN} {FAKE_CODE}"}
        )
    ) as fake:
        outcome = _sender(fake).send(discord_id=FAKE_DISCORD_ID, code=FAKE_CODE)

    assert outcome == "BOT_AUTH_FAILED"
    assert FAKE_BOT_TOKEN not in outcome
    assert FAKE_CODE not in outcome


def test_server_error_is_classified_as_http_status() -> None:
    with DiscordLoopback(lambda _request: json_response(500, {})) as fake:
        outcome = _sender(fake).send(discord_id=FAKE_DISCORD_ID, code=FAKE_CODE)

    assert outcome == "HTTP_500"


def test_rate_limit_is_retried_twice_then_classified() -> None:
    with DiscordLoopback(
        lambda _request: json_response(
            429, {"retry_after": 0.01}, headers={"Retry-After": "0.01"}
        )
    ) as fake:
        sleeps = Sleeps([])
        outcome = _sender(fake, sleeps=sleeps).send(
            discord_id=FAKE_DISCORD_ID, code=FAKE_CODE
        )

    assert outcome == "RATE_LIMITED"
    assert len(fake.snapshot()) == 3
    assert sleeps.calls == [0.01, 0.01]


def test_rate_limit_then_success_is_sent() -> None:
    answers = iter(
        [
            json_response(429, {}, headers={"Retry-After": "0.02"}),
            _channel_ok(),
            _message_ok(),
        ]
    )

    with DiscordLoopback(lambda _request: next(answers)) as fake:
        sleeps = Sleeps([])
        outcome = _sender(fake, sleeps=sleeps).send(
            discord_id=FAKE_DISCORD_ID, code=FAKE_CODE
        )

    assert outcome == "SENT"
    assert sleeps.calls == [0.02]
    assert len(fake.snapshot()) == 3


def test_a_retry_after_beyond_the_remaining_validity_is_not_slept() -> None:
    with DiscordLoopback(
        lambda _request: json_response(429, {}, headers={"Retry-After": "20"})
    ) as fake:
        sleeps = Sleeps([])
        outcome = _sender(fake, max_wait_seconds=5.0, sleeps=sleeps).send(
            discord_id=FAKE_DISCORD_ID, code=FAKE_CODE
        )

    assert outcome == "RATE_LIMITED"
    assert sleeps.calls == []
    assert len(fake.snapshot()) == 1


def test_transport_failure_is_classified_without_raising() -> None:
    # Port 1 on loopback refuses the connection; no external network is used.
    sender = DiscordDmOtpSender(
        config=_config(),
        transport=UrllibTransport(),
        base_url="http://127.0.0.1:1",
        timeout=0.5,
    )

    outcome = sender.send(discord_id=FAKE_DISCORD_ID, code=FAKE_CODE)

    assert outcome == "TRANSPORT_ERROR"


def test_outcome_and_logs_never_carry_the_code_token_or_discord_id(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="asec.notification_delivery")

    with DiscordLoopback(
        lambda _request: json_response(
            403, {"code": 50007, "message": f"{FAKE_CODE} {FAKE_BOT_TOKEN}"}
        )
    ) as fake:
        sender = _sender(fake)
        sender.send(discord_id=FAKE_DISCORD_ID, code=FAKE_CODE)

    assert sender.outcomes == ("DM_CLOSED",)
    assert FAKE_CODE not in repr(sender)
    assert FAKE_BOT_TOKEN not in repr(sender)
    assert FAKE_CODE not in caplog.text
    assert FAKE_BOT_TOKEN not in caplog.text
    assert FAKE_DISCORD_ID not in caplog.text


def test_request_otp_returns_the_same_202_for_known_unknown_and_inactive(
    tmp_path: Path,
) -> None:
    """D1 anti-enumeration: the route body and status never vary."""
    from tests.api_fixtures import (
        ADMIN_ROLL,
        AH_ROLL,
        INACTIVE_ROLL,
        NO_DISCORD_ROLL,
        UNKNOWN_ROLL,
        build_harness,
    )

    with DiscordLoopback(
        lambda request: _channel_ok()
        if request.path == CHANNEL_PATH
        else json_response(403, {"code": 50007})
    ) as fake:
        sender = _sender(fake)
        harness = build_harness(tmp_path, sender=sender)  # type: ignore[arg-type]

        responses = [
            harness.request_code(roll)
            for roll in (
                AH_ROLL,
                UNKNOWN_ROLL,
                INACTIVE_ROLL,
                NO_DISCORD_ROLL,
                ADMIN_ROLL,
            )
        ]

    assert {response.status for response in responses} == {202}
    assert {response.body for response in responses} == {b'{"status":"accepted"}'}
    assert FAKE_CODE not in "".join(response.body.decode() for response in responses)

def test_no_mutual_guilds_after_open_is_classified_as_dm_closed() -> None:
    with DiscordLoopback(
        lambda request: _channel_ok()
        if request.path == CHANNEL_PATH
        else json_response(403, {"code": 50278, "message": "no mutual guilds"})
    ) as fake:
        sender = _sender(fake)
        outcome = sender.send(discord_id=FAKE_DISCORD_ID, code=FAKE_CODE)

        assert outcome == "DM_CLOSED"
        assert sender.outcomes == ("DM_CLOSED",)