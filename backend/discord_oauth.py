"""Optional Discord OAuth2 identify linking (Slice 6; OD-F-5, EIR-06).

* ``start_link`` creates a single-use state token (default 10-min TTL), stores
  only its SHA-256 hash, and returns the Discord authorize URL (scope=identify).
* ``handle_callback`` atomically consumes the state token, exchanges the code
  with Discord (using backend-only ``DISCORD_CLIENT_SECRET``), verifies the
  user is a member of ``DISCORD_GUILD_ID``, and stores a short-lived pending
  confirmation token without writing ``person.discord_user_id`` yet.
* ``confirm_link`` verifies the confirmation token, refuses to overwrite an
  existing ``discord_user_id`` on the person or steal one already linked to
  another person, and saves the link once.
* No self-service disconnect or overwrite endpoint exists.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

from backend.bucketing import parse_event_time
from backend.config import DiscordIntegrationSettings
from backend.db.connection import transaction
from backend.discord_adapter import DISCORD_USER_AGENT

DISCORD_API_BASE = "https://discord.com/api/v10"
DISCORD_AUTHORIZE_URL = "https://discord.com/oauth2/authorize"

REASON_NOT_CONFIGURED = "NOT_CONFIGURED"
REASON_ALREADY_LINKED = "ALREADY_LINKED"
REASON_DISCORD_TAKEN = "DISCORD_TAKEN"
REASON_INVALID_STATE = "INVALID_STATE"
REASON_EXPIRED_STATE = "EXPIRED_STATE"
REASON_NOT_GUILD_MEMBER = "NOT_GUILD_MEMBER"
REASON_OAUTH_FAILED = "OAUTH_FAILED"
REASON_INVALID_CONFIRM = "INVALID_CONFIRM"


class DiscordOAuthError(Exception):
    def __init__(self, reason: str, message: str | None = None) -> None:
        self.reason = reason
        self.message = message or reason
        super().__init__(self.message)


class DiscordOAuthClient(Protocol):
    def exchange_code(
        self, *, code: str, redirect_uri: str, settings: DiscordIntegrationSettings
    ) -> str: ...

    def get_user_id(self, *, access_token: str) -> str: ...

    def is_guild_member(
        self, *, discord_user_id: str, guild_id: str, bot_token: str
    ) -> bool: ...


class UrllibDiscordOAuthClient:
    """Minimal stdlib Discord OAuth2 client (identify scope only)."""

    def exchange_code(
        self, *, code: str, redirect_uri: str, settings: DiscordIntegrationSettings
    ) -> str:
        if not settings.client_id or not settings.client_secret:
            raise DiscordOAuthError(REASON_NOT_CONFIGURED)
        data = urllib.parse.urlencode(
            {
                "client_id": settings.client_id,
                "client_secret": settings.client_secret,
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            f"{DISCORD_API_BASE}/oauth2/token",
            data=data,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": DISCORD_USER_AGENT,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, json.JSONDecodeError, OSError) as error:
            raise DiscordOAuthError(REASON_OAUTH_FAILED) from error
        token = payload.get("access_token") if isinstance(payload, dict) else None
        if not isinstance(token, str) or token == "":
            raise DiscordOAuthError(REASON_OAUTH_FAILED)
        return token

    def get_user_id(self, *, access_token: str) -> str:
        req = urllib.request.Request(
            f"{DISCORD_API_BASE}/users/@me",
            headers={
                "Authorization": f"Bearer {access_token}",
                "User-Agent": DISCORD_USER_AGENT,
            },
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, json.JSONDecodeError, OSError) as error:
            raise DiscordOAuthError(REASON_OAUTH_FAILED) from error
        user_id = payload.get("id") if isinstance(payload, dict) else None
        if not isinstance(user_id, str) or not user_id.isdigit():
            raise DiscordOAuthError(REASON_OAUTH_FAILED)
        return user_id

    def is_guild_member(
        self, *, discord_user_id: str, guild_id: str, bot_token: str
    ) -> bool:
        req = urllib.request.Request(
            f"{DISCORD_API_BASE}/guilds/{urllib.parse.quote(guild_id, safe='')}"
            f"/members/{urllib.parse.quote(discord_user_id, safe='')}",
            headers={
                "Authorization": f"Bot {bot_token}",
                "User-Agent": DISCORD_USER_AGENT,
            },
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return int(getattr(resp, "status", 200)) == 200
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return False
            raise DiscordOAuthError(REASON_OAUTH_FAILED) from error
        except (urllib.error.URLError, OSError) as error:
            raise DiscordOAuthError(REASON_OAUTH_FAILED) from error


@dataclass(frozen=True)
class StartLinkResult:
    authorize_url: str
    expires_at: str


@dataclass(frozen=True)
class CallbackConfirmation:
    confirm_token: str
    person_id: int
    asec_name: str
    roll_number: str
    discord_user_id: str


@dataclass(frozen=True)
class ConfirmLinkResult:
    person_id: int
    discord_user_id: str


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _canonical_instant(value: str) -> datetime:
    return parse_event_time(value)


def start_link(
    connection: sqlite3.Connection,
    *,
    person_id: int,
    public_base_url: str,
    settings: DiscordIntegrationSettings,
    now: str,
) -> StartLinkResult:
    """Create a single-use OAuth2 state token and return the Discord authorize URL."""
    if (
        not settings.client_id
        or not settings.client_secret
        or not settings.guild_id
        or not settings.bot_token
    ):
        raise DiscordOAuthError(REASON_NOT_CONFIGURED)

    with transaction(connection):
        person = connection.execute(
            "SELECT active, discord_user_id FROM person WHERE id = ?",
            (person_id,),
        ).fetchone()
        if person is None or int(person["active"]) != 1:
            raise DiscordOAuthError(REASON_INVALID_STATE)
        if person["discord_user_id"] is not None:
            raise DiscordOAuthError(
                REASON_ALREADY_LINKED,
                "A Discord account is already linked to this profile.",
            )

        instant = _canonical_instant(now)
        expires_at = (
            instant + timedelta(seconds=settings.oauth_state_ttl_seconds)
        ).astimezone(UTC).isoformat()
        raw_state = secrets.token_urlsafe(32)
        connection.execute(
            "INSERT INTO discord_oauth_state"
            " (state_hash, person_id, created_at, expires_at)"
            " VALUES (?, ?, ?, ?)",
            (_sha256(raw_state), person_id, instant.astimezone(UTC).isoformat(), expires_at),
        )

    redirect_uri = f"{public_base_url.rstrip('/')}/auth/discord/callback"
    query = urllib.parse.urlencode(
        {
            "client_id": settings.client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": "identify",
            "state": raw_state,
        }
    )
    return StartLinkResult(
        authorize_url=f"{DISCORD_AUTHORIZE_URL}?{query}",
        expires_at=expires_at,
    )


def handle_callback(
    connection: sqlite3.Connection,
    *,
    state: str,
    code: str,
    public_base_url: str,
    settings: DiscordIntegrationSettings,
    now: str,
    client: DiscordOAuthClient | None = None,
) -> CallbackConfirmation:
    """Validate single-use state, exchange code, check guild membership, return confirmation."""
    if (
        not settings.client_id
        or not settings.client_secret
        or not settings.guild_id
        or not settings.bot_token
    ):
        raise DiscordOAuthError(REASON_NOT_CONFIGURED)
    if state.strip() == "" or code.strip() == "":
        raise DiscordOAuthError(REASON_INVALID_STATE)

    instant = _canonical_instant(now)
    state_hash = _sha256(state.strip())

    # Consume single-use state atomically before contacting Discord.
    with transaction(connection):
        row = connection.execute(
            "SELECT * FROM discord_oauth_state WHERE state_hash = ?",
            (state_hash,),
        ).fetchone()
        if row is None or row["consumed_at"] is not None:
            raise DiscordOAuthError(REASON_INVALID_STATE)
        if _canonical_instant(str(row["expires_at"])) <= instant:
            connection.execute(
                "UPDATE discord_oauth_state SET consumed_at = ? WHERE state_hash = ?",
                (instant.astimezone(UTC).isoformat(), state_hash),
            )
            raise DiscordOAuthError(REASON_EXPIRED_STATE)
        person_id = int(row["person_id"])
        connection.execute(
            "UPDATE discord_oauth_state SET consumed_at = ? WHERE state_hash = ?",
            (instant.astimezone(UTC).isoformat(), state_hash),
        )

    oauth_client = UrllibDiscordOAuthClient() if client is None else client
    redirect_uri = f"{public_base_url.rstrip('/')}/auth/discord/callback"
    access_token = oauth_client.exchange_code(
        code=code.strip(),
        redirect_uri=redirect_uri,
        settings=settings,
    )
    discord_user_id = oauth_client.get_user_id(access_token=access_token)
    if not oauth_client.is_guild_member(
        discord_user_id=discord_user_id,
        guild_id=settings.guild_id,
        bot_token=settings.bot_token,
    ):
        raise DiscordOAuthError(
            REASON_NOT_GUILD_MEMBER,
            "You must join the festival Discord server before linking.",
        )

    confirm_token = secrets.token_urlsafe(32)
    confirm_hash = _sha256(confirm_token)
    with transaction(connection):
        person = connection.execute(
            "SELECT name, roll_number, active, discord_user_id FROM person WHERE id = ?",
            (person_id,),
        ).fetchone()
        if person is None or int(person["active"]) != 1:
            raise DiscordOAuthError(REASON_INVALID_STATE)
        if person["discord_user_id"] is not None:
            raise DiscordOAuthError(REASON_ALREADY_LINKED)
        taken = connection.execute(
            "SELECT id FROM person WHERE discord_user_id = ? AND id != ?",
            (discord_user_id, person_id),
        ).fetchone()
        if taken is not None:
            raise DiscordOAuthError(
                REASON_DISCORD_TAKEN,
                "This Discord account is already linked to another person.",
            )
        connection.execute(
            "UPDATE discord_oauth_state"
            " SET pending_discord_id = ?, pending_confirm_hash = ?"
            " WHERE state_hash = ?",
            (discord_user_id, confirm_hash, state_hash),
        )

    return CallbackConfirmation(
        confirm_token=confirm_token,
        person_id=person_id,
        asec_name=str(person["name"]),
        roll_number=str(person["roll_number"]),
        discord_user_id=discord_user_id,
    )


def confirm_link(
    connection: sqlite3.Connection,
    *,
    confirm_token: str,
    now: str,
) -> ConfirmLinkResult:
    """Complete Discord linking after the user explicitly confirms name and roll."""
    if confirm_token.strip() == "":
        raise DiscordOAuthError(REASON_INVALID_CONFIRM)
    confirm_hash = _sha256(confirm_token.strip())
    instant = _canonical_instant(now)

    with transaction(connection):
        row = connection.execute(
            "SELECT * FROM discord_oauth_state WHERE pending_confirm_hash = ?",
            (confirm_hash,),
        ).fetchone()
        if row is None or row["pending_discord_id"] is None:
            raise DiscordOAuthError(REASON_INVALID_CONFIRM)
        if _canonical_instant(str(row["expires_at"])) <= instant:
            raise DiscordOAuthError(REASON_EXPIRED_STATE)

        person_id = int(row["person_id"])
        discord_user_id = str(row["pending_discord_id"])

        person = connection.execute(
            "SELECT active, discord_user_id FROM person WHERE id = ?",
            (person_id,),
        ).fetchone()
        if person is None or int(person["active"]) != 1:
            raise DiscordOAuthError(REASON_INVALID_CONFIRM)
        if person["discord_user_id"] is not None:
            raise DiscordOAuthError(REASON_ALREADY_LINKED)
        taken = connection.execute(
            "SELECT id FROM person WHERE discord_user_id = ? AND id != ?",
            (discord_user_id, person_id),
        ).fetchone()
        if taken is not None:
            raise DiscordOAuthError(REASON_DISCORD_TAKEN)

        connection.execute(
            "UPDATE person SET discord_user_id = ? WHERE id = ?",
            (discord_user_id, person_id),
        )
        connection.execute(
            "UPDATE discord_oauth_state"
            " SET pending_confirm_hash = NULL"
            " WHERE state_hash = ?",
            (row["state_hash"],),
        )
    return ConfirmLinkResult(person_id=person_id, discord_user_id=discord_user_id)
