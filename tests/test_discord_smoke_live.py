"""D4: ``discord-smoke`` as a live-readiness checklist.

The command answers, one row at a time: is the token accepted, is the bot in a
guild, can it read the channel, do messages carry content or is the Message
Content intent off, does the page ingest, and (opt-in) can it open a DM. Every
transport is scripted here; the suite makes no network call. No row or error
line may contain a token, a channel id, a guild id, a user id or message text.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

import pytest

from backend.__main__ import PRODUCTION_DB_PATH_KEY, main
from backend.config import Config
from backend.discord_adapter import HttpResponse

TOKEN = "fake-smoke-token-not-real"
CHANNEL_ID = "222333444555666777"
GUILD_ID = "111000222333444555"
BOT_ID = "999000111222333444"
DM_ID = "888000111222333444"
DM_CHANNEL_ID = "777000111222333444"


def _response(status: int = 200, payload: object = None) -> HttpResponse:
    return HttpResponse(
        status=status,
        headers={},
        body=json.dumps([] if payload is None else payload).encode("utf-8"),
    )


def _message(message_id: str, *, content: str = "hello") -> dict[str, Any]:
    return {
        "id": message_id,
        "channel_id": CHANNEL_ID,
        "content": content,
        "timestamp": "2026-12-15T09:00:00.000000+00:00",
        "type": 0,
        "author": {"id": "555000111222333444", "bot": False},
    }


class RoutedTransport:
    """Dispatch by URL path and record every request; GET and POST."""

    def __init__(self, routes: Mapping[str, HttpResponse]) -> None:
        self.routes = dict(routes)
        self.requests: list[dict[str, Any]] = []

    def _answer(self, url: str) -> HttpResponse:
        path = urlsplit(url).path
        self.requests.append({"path": path, "url": url})
        if path not in self.routes:
            raise AssertionError(f"unexpected request path: {path}")
        return self.routes[path]

    def request(self, *, url: str, headers: Mapping[str, str], timeout: float):
        return self._answer(url)

    def post(
        self,
        *,
        url: str,
        headers: Mapping[str, str],
        body: bytes,
        timeout: float,
    ) -> HttpResponse:
        return self._answer(url)


def _healthy_routes(*, messages: list[dict[str, Any]] | None = None):
    return {
        "/api/v10/users/@me": _response(200, {"id": BOT_ID}),
        "/api/v10/users/@me/guilds": _response(200, [{"id": GUILD_ID}]),
        f"/api/v10/channels/{CHANNEL_ID}/messages": _response(
            200, [_message("100")] if messages is None else messages
        ),
    }


def _run(
    argv: list[str],
    transport: RoutedTransport,
    *,
    config_values: Mapping[str, str] | None = None,
) -> int:
    values = {"DISCORD_BOT_TOKEN": TOKEN}
    if config_values is not None:
        values.update(config_values)
    return main(["discord-smoke", *argv], config=Config(values), transport=transport)


def _assert_no_identifiers(text: str) -> None:
    for value in (TOKEN, CHANNEL_ID, GUILD_ID, BOT_ID, DM_ID, DM_CHANNEL_ID):
        assert value not in text


def test_a_valid_token_guild_and_channel_pass_every_check(
    capsys: pytest.CaptureFixture[str],
) -> None:
    transport = RoutedTransport(_healthy_routes())

    code = _run(["--channel-id", CHANNEL_ID], transport)

    out = capsys.readouterr().out
    assert code == 0
    assert "discord-smoke: 5 passed, 0 failed, 0 skipped" in out
    assert "guild-membership" in out and "1 guild(s)" in out
    assert "channel-read" in out and "fetched=1" in out
    assert "1/1 message(s) carried content" in out
    assert "stored=1 duplicates=0" in out
    _assert_no_identifiers(out)


def test_a_rejected_token_fails_once_and_skips_the_rest(
    capsys: pytest.CaptureFixture[str],
) -> None:
    routes = _healthy_routes()
    routes["/api/v10/users/@me"] = _response(401, {"message": "bad token"})
    transport = RoutedTransport(routes)

    code = _run(["--channel-id", CHANNEL_ID], transport)

    out = capsys.readouterr().out
    assert code == 2
    assert "discord-smoke: 0 passed, 1 failed, 4 skipped" in out
    assert "HTTP 401" in out
    assert [request["path"] for request in transport.requests] == ["/api/v10/users/@me"]
    _assert_no_identifiers(out)


def test_a_bot_in_no_guild_is_a_failure(
    capsys: pytest.CaptureFixture[str],
) -> None:
    routes = _healthy_routes()
    routes["/api/v10/users/@me/guilds"] = _response(200, [])
    transport = RoutedTransport(routes)

    code = _run(["--channel-id", CHANNEL_ID], transport)

    out = capsys.readouterr().out
    assert code == 2
    assert "the bot is in no guild" in out
    assert "discord-smoke: 4 passed, 1 failed, 0 skipped" in out


def test_an_unreadable_channel_reports_http_403_and_skips_the_page_checks(
    capsys: pytest.CaptureFixture[str],
) -> None:
    routes = _healthy_routes()
    routes[f"/api/v10/channels/{CHANNEL_ID}/messages"] = _response(403, {})
    transport = RoutedTransport(routes)

    code = _run(["--channel-id", CHANNEL_ID], transport)

    out = capsys.readouterr().out
    assert code == 2
    assert "HTTP 403" in out
    assert "discord-smoke: 2 passed, 1 failed, 2 skipped" in out
    _assert_no_identifiers(out)


def test_a_fully_empty_page_points_at_the_message_content_intent(
    capsys: pytest.CaptureFixture[str],
) -> None:
    routes = _healthy_routes(messages=[_message("200", content="")])
    transport = RoutedTransport(routes)

    code = _run(["--channel-id", CHANNEL_ID], transport)

    out = capsys.readouterr().out
    assert code == 2
    assert "Message Content intent is" in out
    assert "discord-smoke: 4 passed, 1 failed, 0 skipped" in out


def test_an_empty_channel_skips_the_content_check_rather_than_passing_it(
    capsys: pytest.CaptureFixture[str],
) -> None:
    transport = RoutedTransport(_healthy_routes(messages=[]))

    code = _run(["--channel-id", CHANNEL_ID], transport)

    out = capsys.readouterr().out
    assert code == 0
    assert "no non-system messages to inspect" in out
    assert "stored=0 duplicates=0" in out
    assert "discord-smoke: 4 passed, 0 failed, 1 skipped" in out


def test_the_dm_probe_requires_the_ownership_acknowledgement(
    capsys: pytest.CaptureFixture[str],
) -> None:
    transport = RoutedTransport(_healthy_routes())

    code = _run(["--channel-id", CHANNEL_ID, "--dm-self", DM_ID], transport)

    captured = capsys.readouterr()
    assert code == 2
    assert "usage: python -m backend discord-smoke" in captured.err
    assert transport.requests == []


def test_the_ownership_flag_alone_is_rejected(
    capsys: pytest.CaptureFixture[str],
) -> None:
    transport = RoutedTransport(_healthy_routes())

    code = _run(
        ["--channel-id", CHANNEL_ID, "--i-own-this-account"], transport
    )

    assert code == 2
    assert transport.requests == []
    capsys.readouterr()


def test_an_acknowledged_dm_probe_opens_a_dm_and_reports_pass(
    capsys: pytest.CaptureFixture[str],
) -> None:
    routes = _healthy_routes()
    routes["/api/v10/users/@me/channels"] = _response(200, {"id": DM_CHANNEL_ID})
    transport = RoutedTransport(routes)

    code = _run(
        [
            "--channel-id",
            CHANNEL_ID,
            "--dm-self",
            DM_ID,
            "--i-own-this-account",
        ],
        transport,
    )

    out = capsys.readouterr().out
    assert code == 0
    assert "the bot can open a DM with this account" in out
    assert "discord-smoke: 6 passed, 0 failed, 0 skipped" in out
    _assert_no_identifiers(out)


def test_a_closed_dm_fails_the_probe_without_leaking_the_account(
    capsys: pytest.CaptureFixture[str],
) -> None:
    routes = _healthy_routes()
    routes["/api/v10/users/@me/channels"] = _response(403, {"code": 50007})
    transport = RoutedTransport(routes)

    code = _run(
        [
            "--channel-id",
            CHANNEL_ID,
            "--dm-self",
            DM_ID,
            "--i-own-this-account",
        ],
        transport,
    )

    out = capsys.readouterr().out
    assert code == 2
    assert "discord-smoke: 5 passed, 1 failed, 0 skipped" in out
    _assert_no_identifiers(out)


def test_the_smoke_still_refuses_the_production_database_path(
    tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    database = tmp_path / "prod.db"
    transport = RoutedTransport(_healthy_routes())

    code = _run(
        ["--channel-id", CHANNEL_ID, "--db", str(database)],
        transport,
        config_values={PRODUCTION_DB_PATH_KEY: str(database)},
    )

    captured = capsys.readouterr()
    assert code == 2
    assert "production" in captured.err.lower()
    assert transport.requests == []
