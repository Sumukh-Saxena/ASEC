"""Discord ``/task`` slash command handler (Slice 8; OD-F-6, EIR-06).

* Verifies Ed25519 signature against ``DISCORD_PUBLIC_KEY`` using ``cryptography``.
* Handles PING (type 1) -> PONG (type 1).
* Ephemeral/private responses (``flags = 64``), capped at 2000 chars.
* Idempotent on ``interaction_id`` via ``discord_interaction``.
* Restricts to ``DISCORD_GUILD_ID`` and active AH / Head / FCO callers
  (FC is deliberately not added to the slash command).
* Options in order: ``description`` (required), ``assignees`` (optional single
  comma-separated string of ``<@id>`` / ``<@!id>`` user mentions, duplicates
  ignored), ``people`` (optional int; blank = unlimited; rejected when
  ``assignees`` is given), ``vertical`` (required if caller has several or is FCO).
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Mapping
from typing import Any

from backend import review
from backend.db.connection import transaction

DISCORD_MESSAGE_LIMIT = 2000
EPHEMERAL_FLAG = 64
_USER_MENTION_RE = re.compile(r"^<@!?(\d+)>$")


def verify_discord_signature(
    *,
    public_key_hex: str,
    signature_hex: str,
    timestamp: str,
    body: bytes,
) -> bool:
    """Verify Discord's Ed25519 interaction signature."""
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PublicKey,
        )
    except ImportError:
        return False

    try:
        key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_key_hex))
        signature = bytes.fromhex(signature_hex)
        key.verify(signature, timestamp.encode("utf-8") + body)
        return True
    except (ValueError, InvalidSignature):
        return False


def _ephemeral_reply(content: str) -> dict[str, Any]:
    text = content
    if len(text) > DISCORD_MESSAGE_LIMIT:
        text = text[: DISCORD_MESSAGE_LIMIT - 3] + "..."
    return {
        "type": 4,
        "data": {
            "content": text,
            "flags": EPHEMERAL_FLAG,
        },
    }


def _extract_options(
    data: Mapping[str, Any],
) -> dict[str, Any]:
    raw_options = data.get("options")
    if not isinstance(raw_options, list):
        return {}
    result: dict[str, Any] = {}
    for item in raw_options:
        if isinstance(item, Mapping) and isinstance(item.get("name"), str):
            result[item["name"]] = item.get("value")
    return result


def handle_interaction(
    connection: sqlite3.Connection,
    *,
    payload: Mapping[str, Any],
    configured_guild_id: str | None,
    now: str,
) -> dict[str, Any]:
    """Process one verified Discord interaction payload idempotently."""
    interaction_type = payload.get("type")
    if interaction_type == 1:
        return {"type": 1}

    interaction_id = str(payload.get("id") or "").strip()
    with transaction(connection):
        if interaction_id:
            cached = connection.execute(
                "SELECT response_json FROM discord_interaction WHERE interaction_id = ?",
                (interaction_id,),
            ).fetchone()
            if cached is not None:
                parsed = json.loads(str(cached["response_json"]))
                if isinstance(parsed, dict):
                    return parsed

        reply = _dispatch_command(
            connection, payload=payload, configured_guild_id=configured_guild_id
        )
        if interaction_id:
            connection.execute(
                "INSERT INTO discord_interaction"
                " (interaction_id, response_json, created_at)"
                " VALUES (?, ?, ?)",
                (interaction_id, json.dumps(reply), now),
            )
    return reply


def _dispatch_command(
    connection: sqlite3.Connection,
    *,
    payload: Mapping[str, Any],
    configured_guild_id: str | None,
) -> dict[str, Any]:
    if not configured_guild_id or str(payload.get("guild_id") or "") != configured_guild_id:
        return _ephemeral_reply("This command is only allowed in the configured festival server.")

    data = payload.get("data")
    if not isinstance(data, Mapping) or data.get("name") != "task":
        return _ephemeral_reply("Unknown command.")

    member = payload.get("member")
    user = member.get("user") if isinstance(member, Mapping) else payload.get("user")
    discord_id = str(user.get("id") or "") if isinstance(user, Mapping) else ""
    if not discord_id:
        return _ephemeral_reply("Could not identify your Discord account.")

    caller = connection.execute(
        "SELECT id, name, role, active FROM person WHERE discord_user_id = ?",
        (discord_id,),
    ).fetchone()
    if caller is None or int(caller["active"]) != 1:
        return _ephemeral_reply(
            "Your Discord account is not linked to an active ASEC profile."
        )

    caller_id = int(caller["id"])
    caller_role = str(caller["role"]).strip()
    if caller_role not in ("AH", "Head", "FCO"):
        return _ephemeral_reply("Only AH, Head, and FCO can use /task.")

    options = _extract_options(data)
    description = str(options.get("description") or "").strip()
    if not description:
        return _ephemeral_reply("A task description is required.")

    raw_assignees = options.get("assignees")
    assignees_text = raw_assignees.strip() if isinstance(raw_assignees, str) else ""
    raw_people = options.get("people")
    raw_vertical = options.get("vertical")

    if assignees_text and raw_people is not None:
        return _ephemeral_reply(
            f"Do not specify both assignees and people.\nDescription: {description}"
        )

    # Resolve target vertical.
    caller_verticals = [
        int(row["vertical_id"])
        for row in connection.execute(
            "SELECT vertical_id FROM person_vertical"
            " WHERE person_id = ? ORDER BY vertical_id",
            (caller_id,),
        ).fetchall()
    ]
    target_vertical_id: int | None = None
    if raw_vertical is not None and str(raw_vertical).strip() != "":
        vert_text = str(raw_vertical).strip()
        if vert_text.isdigit():
            row = connection.execute(
                "SELECT id FROM vertical WHERE id = ?", (int(vert_text),)
            ).fetchone()
        else:
            row = connection.execute(
                "SELECT id FROM vertical WHERE lower(name) = lower(?)", (vert_text,)
            ).fetchone()
        if row is None:
            return _ephemeral_reply(
                f"Invalid vertical: {vert_text}.\nDescription: {description}"
            )
        target_vertical_id = int(row["id"])
    elif caller_role == "FCO":
        return _ephemeral_reply(
            f"vertical is required for FCO.\nDescription: {description}"
        )
    elif len(caller_verticals) == 1:
        target_vertical_id = caller_verticals[0]
    else:
        return _ephemeral_reply(
            "vertical is required because you belong to multiple verticals."
            f"\nDescription: {description}"
        )

    # Determine source_vertical_id and task_type.
    if caller_role == "FCO":
        source_vertical_id = target_vertical_id
        task_type = "INTERNAL"
    elif target_vertical_id in caller_verticals:
        source_vertical_id = target_vertical_id
        task_type = "INTERNAL"
    else:
        source_vertical_id = caller_verticals[0]
        task_type = "CROSS_VERTICAL"

    # Parse assignees string (strict mention-only, duplicates ignored).
    invalid_items: list[str] = []
    assignee_ids: list[int] = []
    seen_ids: set[int] = set()
    if assignees_text:
        tokens = [t.strip() for t in assignees_text.split(",") if t.strip()]
        for token in tokens:
            match = _USER_MENTION_RE.match(token)
            if match is None:
                invalid_items.append(f"{token} (must be a user @mention)")
                continue
            mentioned_discord_id = match.group(1)
            person_row = connection.execute(
                "SELECT id, role, active FROM person WHERE discord_user_id = ?",
                (mentioned_discord_id,),
            ).fetchone()
            if person_row is None or int(person_row["active"]) != 1:
                invalid_items.append(
                    f"{token} (not linked; unlinked people can be assigned in the app)"
                )
                continue
            pid = int(person_row["id"])
            if pid in seen_ids:
                continue
            seen_ids.add(pid)
            member_check = connection.execute(
                "SELECT 1 FROM person_vertical WHERE person_id = ? AND vertical_id = ?",
                (pid, target_vertical_id),
            ).fetchone()
            prole = str(person_row["role"]).strip().casefold()
            in_target = member_check is not None
            eligible = False
            if caller_role == "FCO":
                # FCO assigns across all verticals, never FC/FCO/Admin/self.
                eligible = (
                    pid != caller_id
                    and prole in ("head", "ah", "volunteer")
                )
            elif caller_role == "Head":
                if task_type == "CROSS_VERTICAL":
                    # Retained cross-vertical pool: leaders of the receiving
                    # vertical only.
                    eligible = in_target and prole in ("head", "ah")
                else:
                    eligible = in_target and prole in ("ah", "volunteer")
            else:  # AH
                if task_type == "CROSS_VERTICAL":
                    eligible = in_target and prole == "ah"
                elif in_target and pid != caller_id and prole == "volunteer":
                    direct = connection.execute(
                        "SELECT 1 FROM person_vertical"
                        " WHERE person_id = ? AND vertical_id = ?"
                        " AND reports_to = ?",
                        (pid, target_vertical_id, caller_id),
                    ).fetchone()
                    eligible = direct is not None
            if not eligible:
                invalid_items.append(f"{token} (ineligible for this task/vertical)")
                continue
            assignee_ids.append(pid)

        if invalid_items:
            bullets = "\n".join(f"- {item}" for item in invalid_items)
            return _ephemeral_reply(
                f"Task not created. Invalid assignees:\n{bullets}\n"
                f"Description: {description}"
            )
        assignment_mode = "EXPLICIT"
        people_needed: int | None = None
        unlimited = False
    else:
        assignment_mode = "OPEN"
        if raw_people is None:
            people_needed = None
            unlimited = True
        else:
            try:
                count = int(raw_people)
            except (TypeError, ValueError):
                return _ephemeral_reply(
                    f"Invalid people count: {raw_people}.\nDescription: {description}"
                )
            if count < 1:
                return _ephemeral_reply(
                    f"Invalid people count: {count} (must be >= 1).\nDescription: {description}"
                )
            people_needed = count
            unlimited = False

    try:
        result = review.create_task(
            connection,
            actor_person_id=caller_id,
            source_vertical_id=source_vertical_id,
            task_type=task_type,
            assignment_mode=assignment_mode,
            description=description,
            assignee_person_ids=tuple(assignee_ids),
            people_needed=people_needed,
            people_needed_unlimited=unlimited,
            responsible_vertical_id=target_vertical_id,
        )
    except review.ReviewError as error:
        return _ephemeral_reply(
            f"Task not created: {error}\nDescription: {description}"
        )

    status_note = (
        " (pending cross-vertical approval)"
        if result.approval_state == "PENDING"
        else ""
    )
    return _ephemeral_reply(
        f"Task #{result.task_id} created{status_note}.\nDescription: {description}"
    )
