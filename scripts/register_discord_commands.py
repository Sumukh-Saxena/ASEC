"""Register the ``/task`` guild slash command with Discord (Slice 8; OD-F-6).

Usage:
    python scripts/register_discord_commands.py --profile <deployment.toml>

Without a profile, the command uses the explicitly exported legacy variables.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import urllib.error
import urllib.request
from pathlib import Path

from backend.config import load_config
from backend.deployment import DeploymentError, load_deployment_profile
from backend.lifecycle import LifecycleError, verify_profile_database

DISCORD_API_BASE = "https://discord.com/api/v10"
DISCORD_USER_AGENT = "DiscordBot (https://github.com/asec-project/asec, 0.0.1)"


def _load_vertical_choices(db_path: str) -> list[dict[str, str]]:
    conn = sqlite3.connect(Path(db_path).resolve().as_uri() + "?mode=ro", uri=True)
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
    parser = argparse.ArgumentParser(description="Register the guild /task command.")
    parser.add_argument("--profile", type=Path)
    args = parser.parse_args()
    if args.profile is None:
        config = load_config()
    else:
        try:
            profile = load_deployment_profile(args.profile)
            if profile.config.get("DISCORD_GUILD_ID") is None:
                print("Discord is disabled for this profile.", file=sys.stderr)
                return 1
            verify_profile_database(profile.config, profile.database_path)
        except (DeploymentError, LifecycleError) as error:
            print(f"Discord registration refused: {error}", file=sys.stderr)
            return 1
        config = profile.config
    token = (config.get("DISCORD_BOT_TOKEN") or "").strip()
    app_id = (config.get("DISCORD_CLIENT_ID") or "").strip()
    guild_id = (config.get("DISCORD_GUILD_ID") or "").strip()
    db_path = (config.get("ASEC_DB_PATH") or "").strip()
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
