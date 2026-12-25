"""Register the ``/task`` guild slash command with Discord (Slice 8; OD-F-6).

Usage (reads DISCORD_BOT_TOKEN, DISCORD_CLIENT_ID, DISCORD_GUILD_ID, ASEC_DB_PATH):
    python scripts/register_discord_commands.py
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import urllib.error
import urllib.request

DISCORD_API_BASE = "https://discord.com/api/v10"
DISCORD_USER_AGENT = "DiscordBot (https://github.com/asec-project/asec, 0.0.1)"


def _load_vertical_choices(db_path: str) -> list[dict[str, str]]:
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(
            "SELECT id, name FROM vertical ORDER BY name ASC"
        ).fetchall()
    finally:
        conn.close()
    return [
        {"name": str(name)[:100], "value": str(vid)}
        for vid, name in rows[:25]
    ]


def build_command_payload(choices: list[dict[str, str]]) -> dict[str, object]:
    """Options in exact OD-F-6 order: description, assignees, people, vertical."""
    vertical_option: dict[str, object] = {
        "name": "vertical",
        "description": "Target vertical (required if you have several or are FCO)",
        "type": 3,
        "required": False,
    }
    if choices:
        vertical_option["choices"] = choices

    return {
        "name": "task",
        "description": "Create an ASEC task",
        "options": [
            {
                "name": "description",
                "description": "What needs to be done",
                "type": 3,
                "required": True,
            },
            {
                "name": "assignees",
                "description": "Comma-separated @mentions (blank = open task)",
                "type": 3,
                "required": False,
            },
            {
                "name": "people",
                "description": "Headcount for open task (blank = unlimited)",
                "type": 4,
                "required": False,
                "min_value": 1,
            },
            vertical_option,
        ],
    }


def main() -> int:
    token = os.environ.get("DISCORD_BOT_TOKEN", "").strip()
    app_id = os.environ.get("DISCORD_CLIENT_ID", "").strip()
    guild_id = os.environ.get("DISCORD_GUILD_ID", "").strip()
    db_path = os.environ.get("ASEC_DB_PATH", "").strip()
    if not token or not app_id or not guild_id:
        print(
            "DISCORD_BOT_TOKEN, DISCORD_CLIENT_ID, and DISCORD_GUILD_ID are required.",
            file=sys.stderr,
        )
        return 1

    choices = _load_vertical_choices(db_path) if db_path else []
    payload = build_command_payload(choices)
    url = f"{DISCORD_API_BASE}/applications/{app_id}/guilds/{guild_id}/commands"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bot {token}",
            "Content-Type": "application/json",
            "User-Agent": DISCORD_USER_AGENT,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            print(f"Registered /task command (HTTP {resp.status}).")
            return 0
    except urllib.error.HTTPError as error:
        print(f"Discord API error HTTP {error.code}: {error.reason}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
