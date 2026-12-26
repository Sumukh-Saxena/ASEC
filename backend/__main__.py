"""Backend entrypoint: version flag, the Discord smoke and the live runner.

The smoke command is a manual, read-only verification step (owner addition 4
to Phase 9 W5). It reads one page of recent Discord messages, ingests them
through the normal :func:`backend.ingest.ingest_message` path into a scratch
database, and prints counts only — never message content, Discord user ids or
the bot token. It refuses to run against the configured production database
path (:data:`PRODUCTION_DB_PATH_KEY`).

``run-live`` (W8b A3) is the process boundary that drives the W8a live tick:
it reads the token through :meth:`Config.require`, refuses the production path
as a ``--db`` argument and any database already locked to REPLAY, checks the
Message Content readiness once, and then polls at the configured interval
until interrupted. It installs no scheduler and prints counts only.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import sys
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from backend import __version__
from backend.ai.factory import build_ai_adapters, log_ai_status
from backend.alerts import (
    AlertMemo,
    LogAlertSender,
    run_delivery_failure_alert_pass,
)
from backend.backup import BackupError, backup_database, restore_database
from backend.cleanup import CleanupError, CleanupNotDueError, run_festival_cleanup
from backend.config import (
    API_ALLOW_NON_LOOPBACK_KEY,
    ASEC_BACKUP_DIRECTORY_KEY,
    ASEC_PROFILE_PATH_KEY,
    DISCORD_BOT_TOKEN_KEY,
    PUSH_PROVIDER_FCM,
    PUSH_PROVIDER_OFF,
    PUSH_PROVIDER_SIMULATED,
    Config,
    ConfigError,
    load_ai_settings,
    load_alert_settings,
    load_api_settings,
    load_config,
    load_discord_settings,
    load_festival_id,
    load_idempotency_settings,
    load_notification_settings,
    load_production_flag,
    load_push_provider,
    load_retention_settings,
    load_sqlite_settings,
    load_worker_settings,
)
from backend.db.connection import connect, connect_readonly
from backend.db.migrations import MigrationError, apply_migrations, pending_migrations
from backend.delivery_lock import (
    CleanupAlreadyRunning,
    DeliveryAlreadyRunning,
    ServiceAlreadyRunning,
    WorkerAlreadyRunning,
    api_service_lock,
    delivery_lock,
    worker_lock,
)
from backend.deployment import (
    ENVIRONMENT_TESTING,
    LOOPBACK_HOSTS,
    DeploymentError,
    init_deployment,
    is_profile_config,
    load_deployment_profile,
    profile_environment,
    run_doctor,
)
from backend.discord_adapter import (
    DiscordAdapterError,
    DiscordRestSource,
    PollResult,
    PostTransport,
    Transport,
    UrllibTransport,
    check_live_start,
    open_dm_channel,
)
from backend.export import ExportError, export_database
from backend.fcm_sender import (
    FCM_SERVICE_ACCOUNT_JSON_KEY,
    FcmPushSender,
    PushProviderNotConfigured,
)
from backend.group_import import GroupImportError, import_groups_from_file
from backend.ingest import ingest_message
from backend.lifecycle import (
    LifecycleError,
    database_status,
    import_database,
    init_database,
    reset_testing_database,
    verify_profile_database,
)
from backend.logging_setup import setup_logging
from backend.notification_delivery import (
    DeliveryBatch,
    run_delivery_tick,
)
from backend.privacy import (
    PRIVACY_NOTICE_REVIEW_MARKER,
    consent_policy_from_notice,
    load_privacy_notice,
)
from backend.roster import (
    ALLOW_ROUNDED_DISCORD_ID_FLAG,
    CORRECTION_ROUNDED_DISCORD_ID,
    DEFAULT_FAKE_PEOPLE,
    VALID_ROLES,
    PersonCorrectionError,
    RosterError,
    RosterReport,
    add_or_replace_leader,
    apply_roster,
    clear_person_discord_id,
    correct_person_discord_id,
    correct_person_identity,
    format_preview,
    open_read_only,
    read_vertical_ids,
    require_outside_repository,
    seed_fake,
    validate_roster,
)
from backend.simulated_push import SimulatedPushSender
from backend.system_control import is_delivery_paused
from backend.verticals import (
    VerticalError,
    apply_verticals,
    read_existing_verticals,
    validate_verticals,
)
from backend.verticals import (
    format_preview as format_vertical_preview,
)
from backend.worker import LiveTickResult, run_live_tick, run_worker

logger = logging.getLogger("asec.cli")

#: The single documented production database path. ``discord-smoke`` and
#: ``run-live`` refuse a ``--db`` that resolves to it; ``run-live`` without
#: ``--db`` uses it.
PRODUCTION_DB_PATH_KEY = "ASEC_DB_PATH"

_USAGE = (
    "usage: python -m backend discord-smoke --channel-id <id>"
    " [--db <scratch path>]"
    " [--dm-self <discord id> --i-own-this-account]"
)

_LIVE_USAGE = (
    "usage: python -m backend run-live [--db <database path>]"
    " [--interval-seconds <positive number>] [--once]"
)

_DELIVER_USAGE = (
    "usage: python -m backend deliver [--db <database path>]"
    " [--interval-seconds <positive number>] [--once]"
)

_IMPORT_GROUPS_USAGE = (
    "usage: python -m backend import-groups --db <database path>"
    " --file <csv path> [--confirm]"
)

_SERVE_API_USAGE = (
    "usage: python -m backend serve-api [--host <host>] [--port <port>]"
)

_DOCTOR_USAGE = (
    "usage: python -m backend [--profile <deployment.toml>] doctor"
)

_DEPLOYMENT_INIT_USAGE = (
    "usage: python -m backend deployment-init --root <path> --id <edition-id>"
)

_DB_INIT_USAGE = (
    "usage: python -m backend --profile <deployment.toml> db-init"
    " [--adopt-legacy]"
)

_DB_STATUS_USAGE = (
    "usage: python -m backend --profile <deployment.toml> db-status"
)

_DB_IMPORT_USAGE = (
    "usage: python -m backend --profile <deployment.toml> db-import"
    " --from <backup> --to <new-path>"
)

_DB_RESET_USAGE = (
    "usage: python -m backend --profile <deployment.toml> db-reset"
    " --confirm <test-edition-id>"
)

_TEST_SETUP_USAGE = (
    "usage: python -m backend test-setup --root <testing-dir> [--reset]"
)

_ROSTER_CHECK_USAGE = (
    "usage: python -m backend roster-check <csv> [--db <database path>]"
    " [--allow-rounded-discord-id <row[,row...]>]"
)

_ROSTER_LOAD_USAGE = (
    "usage: python -m backend roster-load <csv> --db <database path>"
    " [--commit] [--create-db] [--allow-rounded-discord-id <row[,row...]>]"
)

_ROSTER_CORRECT_USAGE = (
    "usage: python -m backend roster-correct --db <database path>"
    " --roll-number <roll> (--discord-user-id <new id> | --clear)"
    " --reason <text> [--commit] [--allow-rounded-discord-id]"
)

_ROSTER_CORRECT_IDENTITY_USAGE = (
    "usage: python -m backend roster-correct-identity --db <database path>"
    " --roll-number <roll> --field <name|roll_number|phone> --value <new value>"
    " --reason <text> [--commit]"
)

_ROSTER_ADD_LEADER_USAGE = (
    "usage: python -m backend roster-add-leader --db <database path>"
    " --role <Admin|FC|FCO|Head|AH> --name <name> --roll-number <roll>"
    " [--phone <phone>] [--verticals <id;id>] [--reports-to <roll>]"
    " --reason <text> [--commit]"
)

_ROSTER_REPLACE_LEADER_USAGE = (
    "usage: python -m backend roster-replace-leader --db <database path>"
    " --replace-roll-number <old roll> --role <Admin|FC|FCO|Head|AH>"
    " --name <name> --roll-number <new roll> [--phone <phone>]"
    " [--verticals <id;id>] [--reports-to <roll>] --reason <text> [--commit]"
)

_VERTICAL_LOAD_USAGE = (
    "usage: python -m backend vertical-load <csv> --db <database path>"
    " [--commit] [--create-db]"
)

_SEED_FAKE_USAGE = (
    "usage: python -m backend seed-fake --db <database path>"
    " [--people <count>]"
)

_DEMO_PIPELINE_USAGE = (
    "usage: python -m backend demo-pipeline --db <new database path>"
)

_EXPORT_USAGE = (
    "usage: python -m backend export --db <database path>"
    " --destination <directory>"
    " [--unmasked --i-understand-this-contains-real-data]"
)

#: The explicit acknowledgement an unmasked export requires (owner decision D).
_UNMASKED_ACK = "--i-understand-this-contains-real-data"

_OPENAPI_USAGE = "usage: python -m backend openapi [--check]"

#: The checked-in OpenAPI document, relative to the repository root.
_OPENAPI_PATH = (
    Path(__file__).resolve().parent.parent / "docs" / "api" / "openapi.json"
)

#: A fixed instant for the dummy app; the document build never reads a clock.
_OPENAPI_NOW = "1970-01-01T00:00:00+00:00"

#: The one optional mutation header, documented next to the error table.
_IDEMPOTENCY_HEADER = "Idempotency-Key"

#: Only these literals are treated as loopback; anything else needs the
#: explicit API_ALLOW_NON_LOOPBACK flag (W2, O12-6).


def _openapi_connection_factory() -> sqlite3.Connection:
    """A factory that must never be called: the document needs no database."""
    raise RuntimeError("the OpenAPI document is built without a database")


def _build_openapi_spec() -> dict[str, Any]:
    """Build the real app with dummy settings and return its OpenAPI document.

    No database connection, network call, environment value, secret or bound
    port is involved: the connection factory raises if anything tries to use
    it, the clock is a fixed instant, and the configuration is empty (so every
    setting takes its documented default).
    """
    from backend.api import create_app
    from backend.api.errors import ERROR_MESSAGES

    app = create_app(
        connection_factory=_openapi_connection_factory,
        now=lambda: _OPENAPI_NOW,
        # Schema generation never serves requests. Supply a fixed, clearly
        # non-production value because app construction validates the runtime
        # limiter configuration even when the generated app is never started.
        config=Config({"API_RATE_LIMIT_HMAC_KEY": "openapi-schema-only-key-not-for-runtime"}),
        otp_sender=None,
    )
    spec: dict[str, Any] = app.openapi()
    components = spec.setdefault("components", {})
    parameters = components.setdefault("parameters", {})
    parameters["IdempotencyKey"] = {
        "name": _IDEMPOTENCY_HEADER,
        "in": "header",
        "required": False,
        "description": (
            "Optional client key for a mutating request; a replay of the same"
            " key returns the stored response."
        ),
        "schema": {"type": "string", "minLength": 16, "maxLength": 64},
    }
    schemas = components.setdefault("schemas", {})
    schemas["ErrorResponse"] = {
        "type": "object",
        "required": ["error"],
        "properties": {
            "error": {
                "type": "object",
                "required": ["code", "message", "request_id"],
                "properties": {
                    "code": {"type": "string"},
                    "message": {"type": "string"},
                    "request_id": {"type": "string"},
                },
            }
        },
    }
    spec["x-asec-idempotency-key"] = {
        "header": _IDEMPOTENCY_HEADER,
        "component": "#/components/parameters/IdempotencyKey",
    }
    spec["x-asec-error-codes"] = {
        code: {"status": status, "message": message}
        for code, (status, message) in sorted(ERROR_MESSAGES.items())
    }
    return spec


def _render_openapi(spec: dict[str, Any]) -> str:
    """Render deterministically: sorted keys, two-space indent, LF, one newline."""
    return json.dumps(spec, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _run_openapi(args: Sequence[str], *, path: Path | None = None) -> int:
    """Write the document, or check it with ``--check`` and never write on drift."""
    check = False
    if args == ["--check"]:
        check = True
    elif args:
        print(_OPENAPI_USAGE, file=sys.stderr)
        return 2
    from backend.api import ApiConfigurationError

    try:
        spec = _build_openapi_spec()
    except ApiConfigurationError as error:
        print(str(error), file=sys.stderr)
        return 2
    rendered = _render_openapi(spec)
    destination = _OPENAPI_PATH if path is None else path
    if check:
        try:
            with destination.open("r", encoding="utf-8", newline="") as handle:
                existing = handle.read()
        except OSError:
            print(f"openapi drift: {destination} is missing", file=sys.stderr)
            return 1
        if existing != rendered:
            print(f"openapi drift: {destination} is out of date", file=sys.stderr)
            return 1
        print("openapi: up to date")
        return 0
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(rendered, encoding="utf-8", newline="")
    print(f"openapi: wrote {destination}")
    return 0


def _parse_smoke_args(args: Sequence[str]) -> tuple[str, str, str | None] | None:
    channel_id: str | None = None
    database = ":memory:"
    dm_self: str | None = None
    owns_account = False
    index = 0
    while index < len(args):
        option = args[index]
        if option in ("--channel-id", "--db", "--dm-self"):
            if index + 1 >= len(args):
                return None
            value = args[index + 1].strip()
            if value == "":
                return None
            if option == "--channel-id":
                channel_id = value
            elif option == "--db":
                database = value
            else:
                if not value.isascii() or not value.isdigit():
                    return None
                dm_self = value
            index += 2
            continue
        if option == "--i-own-this-account":
            owns_account = True
            index += 1
            continue
        return None
    if channel_id is None:
        return None
    if dm_self is None and owns_account:
        return None
    if dm_self is not None and not owns_account:
        return None
    return channel_id, database, dm_self


def _is_production_path(config: Config, database: str) -> bool:
    if database == ":memory:":
        return False
    production = config.get(PRODUCTION_DB_PATH_KEY)
    if production is None or production.strip() == "":
        return False
    return Path(database).resolve() == Path(production.strip()).resolve()


def _sanitised_smoke_error(error: BaseException) -> str:
    """A short failure reason that never echoes an id, a token or a body."""
    text = str(error)
    match = re.search(r"status (\d{3})", text)
    if match is not None:
        return f"HTTP {match.group(1)}"
    if "transport failure" in text:
        return "transport failure"
    if "rate limit" in text:
        return "rate limited"
    if "invalid JSON" in text:
        return "invalid JSON"
    if "malformed" in text or "non-list" in text:
        return "malformed payload"
    if isinstance(error, sqlite3.Error):
        return "database error"
    return "failed"


def _print_smoke_checks(
    checks: Sequence[tuple[str, str, str | None]],
) -> None:
    """Print one pass/fail row per check plus a summary; no identifiers."""
    passed = sum(1 for _, status, _ in checks if status == "PASS")
    failed = sum(1 for _, status, _ in checks if status == "FAIL")
    skipped = sum(1 for _, status, _ in checks if status == "SKIP")
    print(f"discord-smoke: {passed} passed, {failed} failed, {skipped} skipped")
    for name, status, detail in checks:
        suffix = "" if detail is None else f"  {detail}"
        print(f"  {name:<18}{status:<6}{suffix}")


def _run_discord_smoke(
    args: Sequence[str], *, config: Config, transport: Transport | None
) -> int:
    parsed = _parse_smoke_args(args)
    if parsed is None:
        print(_USAGE, file=sys.stderr)
        return 2
    channel_id, database, dm_self = parsed
    if _is_production_path(config, database):
        print(
            "refusing to run discord-smoke against the production database path"
            f" configured in {PRODUCTION_DB_PATH_KEY}",
            file=sys.stderr,
        )
        return 2
    try:
        setup_logging(config)
        token = config.require(DISCORD_BOT_TOKEN_KEY)
        settings = load_discord_settings(config)
        sqlite_settings = load_sqlite_settings(config)
    except ConfigError as error:
        print(str(error), file=sys.stderr)
        return 2

    source = DiscordRestSource(token=token, transport=transport, settings=settings)
    checks: list[tuple[str, str, str | None]] = []

    def record(name: str, status: str, detail: str | None = None) -> None:
        checks.append((name, status, detail))

    # 1. Token validity: GET /users/@me. A rejected token stops the run so a
    #    broken credential does not spend the retry budget on every check.
    try:
        source.fetch_bot_user_id()
        record("token", "PASS", "accepted")
    except DiscordAdapterError as error:
        record("token", "FAIL", _sanitised_smoke_error(error))
        for name, detail in (
            ("guild-membership", "not run"),
            ("channel-read", "not run"),
            ("message-content", "not run"),
            ("ingest", "not run"),
        ):
            record(name, "SKIP", detail)
        if dm_self is not None:
            record("dm-self", "SKIP", "not run")
        _print_smoke_checks(checks)
        return 2

    # 2. Guild membership: GET /users/@me/guilds. Without a guild the bot can
    #    see no mapped channel, so an empty list is a real failure.
    try:
        guild_ids = source.fetch_guild_ids()
    except DiscordAdapterError as error:
        record("guild-membership", "FAIL", _sanitised_smoke_error(error))
    else:
        if guild_ids:
            record("guild-membership", "PASS", f"{len(guild_ids)} guild(s)")
        else:
            record("guild-membership", "FAIL", "the bot is in no guild")

    # 3. Channel read: one recent page proves View Channel + Read Message
    #    History for this channel. A 403 is the usual "no access" answer. No
    #    alert sender is passed: the smoke reports the counts itself and must
    #    not log a channel id.
    result: PollResult | None = None
    try:
        result = source.poll_latest_page(channel_id=channel_id)
    except DiscordAdapterError as error:
        record("channel-read", "FAIL", _sanitised_smoke_error(error))
    else:
        record("channel-read", "PASS", f"fetched={result.fetched}")

    # 4. Message Content intent: a page whose every message is empty is the
    #    documented signature of the intent being disabled (owner 2). An empty
    #    channel cannot judge it, so that is a SKIP, never a pass.
    inspected = 0 if result is None else len(result.messages)
    if result is None:
        record("message-content", "SKIP", "no page was read")
    elif inspected == 0:
        record("message-content", "SKIP", "no non-system messages to inspect")
    elif result.empty_content >= inspected:
        record(
            "message-content",
            "FAIL",
            "every message had empty content; the Message Content intent is"
            " probably disabled",
        )
    else:
        record(
            "message-content",
            "PASS",
            f"{inspected - result.empty_content}/{inspected}"
            " message(s) carried content",
        )

    # 5. Ingest the page into the scratch database, exactly as the live path
    #    would, and report only counts.
    if result is None:
        record("ingest", "SKIP", "nothing to store")
    else:
        connection = connect(
            database, busy_timeout_ms=sqlite_settings.busy_timeout_ms
        )
        try:
            apply_migrations(connection)
            stored = 0
            duplicates = 0
            for event in result.messages:
                outcome = ingest_message(connection, event)
                if outcome.created:
                    stored += 1
                else:
                    duplicates += 1
        except sqlite3.Error as error:
            record("ingest", "FAIL", _sanitised_smoke_error(error))
        else:
            record("ingest", "PASS", f"stored={stored} duplicates={duplicates}")
        finally:
            connection.close()

    # 6. Optional DM probe: opening the DM (not sending a message) is the step
    #    that fails when the account's DMs are closed. It needs the explicit
    #    "--i-own-this-account" acknowledgement so no one probes a third party.
    if dm_self is not None:
        poster = cast(
            PostTransport,
            transport
            if transport is not None and hasattr(transport, "post")
            else UrllibTransport(),
        )
        try:
            open_dm_channel(
                token=token,
                transport=poster,
                discord_id=dm_self,
                timeout=settings.timeout_seconds,
            )
        except DiscordAdapterError as error:
            record("dm-self", "FAIL", _sanitised_smoke_error(error))
        else:
            record("dm-self", "PASS", "the bot can open a DM with this account")

    _print_smoke_checks(checks)
    return 0 if all(status != "FAIL" for _, status, _ in checks) else 2


def _parse_live_args(
    args: Sequence[str],
) -> tuple[str | None, float | None, bool] | None:
    database: str | None = None
    interval: float | None = None
    once = False
    index = 0
    while index < len(args):
        option = args[index]
        if option in ("--db", "--interval-seconds"):
            if index + 1 >= len(args):
                return None
            value = args[index + 1].strip()
            if value == "":
                return None
            if option == "--db":
                database = value
            else:
                try:
                    parsed = float(value)
                except ValueError:
                    return None
                if parsed <= 0:
                    return None
                interval = parsed
            index += 2
            continue
        if option == "--once":
            once = True
            index += 1
            continue
        return None
    return database, interval, once


def _has_replay_clock(connection: sqlite3.Connection) -> bool:
    row = connection.execute(
        "SELECT 1 FROM source_group_clock WHERE mode = 'REPLAY' LIMIT 1"
    ).fetchone()
    return row is not None


def _mapped_channels(connection: sqlite3.Connection) -> list[tuple[int, str]]:
    rows = connection.execute(
        "SELECT id, discord_channel_id FROM source_group ORDER BY id"
    ).fetchall()
    return [(int(row["id"]), str(row["discord_channel_id"])) for row in rows]


def _print_live_counts(result: LiveTickResult) -> None:
    """Print one cycle's counts only (never content, user ids or the token)."""
    fetched = sum(poll.fetched for poll in result.polls)
    stored = sum(poll.stored for poll in result.polls)
    duplicates = sum(poll.duplicates for poll in result.polls)
    failed = sum(1 for poll in result.polls if poll.failed)
    skipped_replay = sum(1 for poll in result.polls if poll.skipped_replay)
    assigned = result.tick.assigned
    print(
        f"fetched={fetched} stored={stored} duplicates={duplicates}"
        f" failed={failed} skipped_replay={skipped_replay} assigned={assigned}"
    )
    logger.info(
        "run-live tick fetched=%s stored=%s duplicates=%s failed=%s"
        " skipped_replay=%s assigned=%s",
        fetched,
        stored,
        duplicates,
        failed,
        skipped_replay,
        assigned,
    )


def _run_live(
    args: Sequence[str],
    *,
    config: Config,
    transport: Transport | None,
    sleep: Callable[[float], None],
    now: Callable[[], str],
) -> int:
    parsed = _parse_live_args(args)
    if parsed is None:
        print(_LIVE_USAGE, file=sys.stderr)
        return 2
    database_arg, interval_arg, once = parsed
    if database_arg is not None:
        if _is_production_path(config, database_arg):
            print(
                "refusing to run run-live against the production database path"
                f" configured in {PRODUCTION_DB_PATH_KEY}",
                file=sys.stderr,
            )
            return 2
        database = database_arg
    else:
        production = config.get(PRODUCTION_DB_PATH_KEY)
        if production is None or production.strip() == "":
            print(
                f"{PRODUCTION_DB_PATH_KEY} is not set; pass --db or configure the"
                " production database path",
                file=sys.stderr,
            )
            return 2
        database = production.strip()
    try:
        setup_logging(config)
        token = config.require(DISCORD_BOT_TOKEN_KEY)
        discord_settings = load_discord_settings(config)
        worker_settings = load_worker_settings(config)
        alert_settings = load_alert_settings(config)
        sqlite_settings = load_sqlite_settings(config)
        idempotency_settings = load_idempotency_settings(config)
        ai = build_ai_adapters(load_ai_settings(config))
        is_production = load_production_flag(config)
        festival_id = load_festival_id(config)
        privacy_notice = load_privacy_notice(config)
        if is_production and privacy_notice is None:
            raise ConfigError(
                "PRIVACY_NOTICE_VERSION and PRIVACY_NOTICE_FILE must be configured"
                " when ASEC_PRODUCTION is true"
            )
        if (
            is_production
            and privacy_notice is not None
            and PRIVACY_NOTICE_REVIEW_MARKER in privacy_notice.text
        ):
            raise ConfigError(
                f"replace the {PRIVACY_NOTICE_REVIEW_MARKER} marker in PRIVACY_NOTICE_FILE"
                " before starting production run-live"
            )
        consent_policy = consent_policy_from_notice(
            privacy_notice, festival_id=festival_id, required=is_production
        )
    except ConfigError as error:
        print(str(error), file=sys.stderr)
        return 2
    log_ai_status(ai)
    interval = (
        worker_settings.interval_seconds if interval_arg is None else interval_arg
    )
    source = DiscordRestSource(
        token=token, transport=transport, settings=discord_settings
    )
    try:
        with worker_lock(database):
            connection = connect(
                database, busy_timeout_ms=sqlite_settings.busy_timeout_ms
            )
            try:
                apply_migrations(connection)
                if _has_replay_clock(connection):
                    print(
                        "refusing to run run-live against a database in REPLAY mode",
                        file=sys.stderr,
                    )
                    return 2
                mapped = _mapped_channels(connection)
                if not mapped:
                    print(
                        "warning: source_groups=0; no channels to poll",
                        file=sys.stderr,
                    )
                for _group_id, channel_id in mapped:
                    check_live_start(source, channel_id=channel_id)
                failures: dict[int, int] = {}
                sender = LogAlertSender()
                # The API package is imported lazily by the composition root (see
                # tests/test_api_imports.py), exactly once per process.
                from backend.api.idempotency import CleanupThrottle, cleanup_due
                from backend.heartbeat import write_heartbeat

                cleanup_throttle = CleanupThrottle()
                alert_memo = AlertMemo()

                def run_cycle() -> LiveTickResult:
                    result = run_live_tick(
                        connection,
                        source=source,
                        now=now,
                        alert_sender=sender,
                        poll_safety_margin_seconds=(
                            worker_settings.poll_safety_margin_seconds
                        ),
                        poll_alert_after_failures=(
                            worker_settings.poll_alert_after_failures
                        ),
                        consecutive_failures=failures,
                        classifier=ai.classifier,
                        generator=ai.generator,
                        alert_settings=alert_settings,
                        alert_memo=alert_memo,
                        consent_policy=consent_policy,
                    )
                    # Housekeeping only: bounded and throttled, and it never surfaces
                    # an error into the tick (see backend.api.idempotency.cleanup_due).
                    cleanup_due(
                        connection,
                        now=now(),
                        throttle=cleanup_throttle,
                        batch_limit=idempotency_settings.cleanup_batch,
                    )
                    return result

                def run_successful_cycle() -> LiveTickResult:
                    result = run_cycle()
                    if not any(poll.failed for poll in result.polls):
                        write_heartbeat(
                            database,
                            process="worker",
                            timestamp=now(),
                            interval_seconds=interval,
                        )
                    return result

                if once:
                    _print_live_counts(run_successful_cycle())
                    return 0
                run_worker(
                    connection,
                    tick=lambda _instant: _print_live_counts(run_successful_cycle()),
                    stop_event=_SleepingStop(sleep),
                    interval_seconds=interval,
                    backoff_min_seconds=worker_settings.backoff_min_seconds,
                    backoff_max_seconds=worker_settings.backoff_max_seconds,
                )
                return 0
            finally:
                connection.close()
    except WorkerAlreadyRunning:
        print(
            "run-live is already running against this database",
            file=sys.stderr,
        )
        return 2
    except KeyboardInterrupt:
        return 0
    except (DiscordAdapterError, sqlite3.Error) as error:
        print(f"run-live failed: {error}", file=sys.stderr)
        return 2


class _SleepingStop:
    """Adapt the injected sleep to the ``StopEvent`` protocol of ``run_worker``.

    The delivery loop reuses the worker's interval/backoff driver. A stop event
    is never set here: the process stops on Ctrl+C, which propagates out of
    ``wait`` and is turned into a clean exit by ``_run_deliver``.
    """

    def __init__(self, sleep: Callable[[float], None]) -> None:
        self._sleep = sleep

    def is_set(self) -> bool:
        return False

    def wait(self, timeout: float) -> bool:
        self._sleep(timeout)
        return False


def _print_delivery_counts(batch: DeliveryBatch) -> None:
    """Print one tick's counts only (never a token, title or body)."""
    print(
        f"attempted={batch.attempted} sent={batch.sent}"
        f" retrying={batch.retrying} exhausted={batch.exhausted}"
    )
    logger.info(
        "deliver tick attempted=%s sent=%s retrying=%s exhausted=%s",
        batch.attempted,
        batch.sent,
        batch.retrying,
        batch.exhausted,
    )


def _provider_refusal(error: PushProviderNotConfigured) -> str:
    """A sanitized provider refusal: a fixed code, never account content."""
    return f"PUSH_{error.provider_code}"


def _run_deliver(
    args: Sequence[str],
    *,
    config: Config,
    sleep: Callable[[float], None],
    now: Callable[[], str],
    push_sender_factory: Callable[[Config], Any] | None,
) -> int:
    """Drain pending notifications as the one dedicated delivery process.

    Startup refuses before touching any row when the database is missing, the
    key is absent, the sender cannot sign one token, or another process owns
    the delivery lock. The process never migrates the database and never
    creates it: ``serve-api`` and ``deliver`` must point at the same already
    migrated file through the profile database path.

    In managed testing profiles (``ASEC_PUSH_PROVIDER=simulated``) a
    test-only in-process sender is selected before any FCM secret is required;
    simulated delivery is refused in production and only accepts a database
    whose persistent identity is synthetic testing.
    """
    parsed = _parse_live_args(args)
    if parsed is None:
        print(_DELIVER_USAGE, file=sys.stderr)
        return 2
    database_arg, interval_arg, once = parsed
    if database_arg is not None:
        if _is_production_path(config, database_arg):
            print(
                "refusing to run deliver against the production database path"
                f" configured in {PRODUCTION_DB_PATH_KEY}",
                file=sys.stderr,
            )
            return 2
        database = database_arg
    else:
        production = config.get(PRODUCTION_DB_PATH_KEY)
        if production is None or production.strip() == "":
            print(
                f"{PRODUCTION_DB_PATH_KEY} is not set; pass --db or configure the"
                " database path",
                file=sys.stderr,
            )
            return 2
        database = production.strip()
    if not Path(database).is_file():
        print(
            "database does not exist; apply migrations before deliver",
            file=sys.stderr,
        )
        return 2

    try:
        setup_logging(config)
        # The managed handler is the only one in a normal standalone run, but
        # propagating also lets an embedding process (or a test harness)
        # observe the same records without changing what is printed.
        logging.getLogger("asec").propagate = True
        worker_settings = load_worker_settings(config)
        notification_settings = load_notification_settings(config)
        alert_settings = load_alert_settings(config)
        sqlite_settings = load_sqlite_settings(config)
        idempotency_settings = load_idempotency_settings(config)
        provider = load_push_provider(config)
        # Checked before the sender factory so a fake sender cannot hide a
        # missing service account in tests or in a misconfigured deployment.
        # The simulated provider deliberately loads no FCM secret.
        if provider == PUSH_PROVIDER_FCM:
            config.require(FCM_SERVICE_ACCOUNT_JSON_KEY)
        if provider == PUSH_PROVIDER_SIMULATED and load_production_flag(config):
            raise ConfigError(
                "simulated push delivery is disabled when ASEC_PRODUCTION is true"
            )
    except ConfigError as error:
        print(str(error), file=sys.stderr)
        return 2

    if provider == PUSH_PROVIDER_OFF:
        print("delivery disabled (provider=off)")
        return 0

    interval = (
        worker_settings.interval_seconds if interval_arg is None else interval_arg
    )
    try:
        with delivery_lock(database):
            return _deliver_with_locks(
                database=database,
                config=config,
                provider=provider,
                sqlite_settings=sqlite_settings,
                worker_settings=worker_settings,
                notification_settings=notification_settings,
                alert_settings=alert_settings,
                idempotency_settings=idempotency_settings,
                interval=interval,
                once=once,
                now=now,
                sleep=sleep,
                push_sender_factory=push_sender_factory,
            )
    except DeliveryAlreadyRunning:
        print(
            "deliver is already running against this database",
            file=sys.stderr,
        )
        return 2
    except KeyboardInterrupt:
        return 0


def _deliver_with_locks(
    *,
    database: str,
    config: Config,
    provider: str,
    sqlite_settings: Any,
    worker_settings: Any,
    notification_settings: Any,
    alert_settings: Any,
    idempotency_settings: Any,
    interval: float,
    once: bool,
    now: Callable[[], str],
    sleep: Callable[[float], None],
    push_sender_factory: Callable[[Config], Any] | None,
) -> int:
    connection = connect(
        database, busy_timeout_ms=sqlite_settings.busy_timeout_ms
    )
    try:
        if is_profile_config(config):
            try:
                verify_profile_database(
                    config, Path(database), require_verifier=False
                )
            except LifecycleError as error:
                print(f"deliver refused: {error}", file=sys.stderr)
                return 2
        if provider == PUSH_PROVIDER_SIMULATED:
            from backend.db.identity import IdentityError, read_identity

            try:
                identity = read_identity(connection)
            except IdentityError:
                identity = None
            if (
                identity is None
                or identity.environment != "testing"
                or identity.provenance != "synthetic"
            ):
                print(
                    "deliver refused: simulated delivery requires a synthetic"
                    " testing database",
                    file=sys.stderr,
                )
                return 2
        try:
            if push_sender_factory is not None:
                sender = push_sender_factory(config)
            elif provider == PUSH_PROVIDER_SIMULATED:
                sender = SimulatedPushSender(production=False)
            else:
                sender = FcmPushSender(config=config)
        except PushProviderNotConfigured as error:
            print(_provider_refusal(error), file=sys.stderr)
            return 2
        except ConfigError as error:
            print(str(error), file=sys.stderr)
            return 2

        try:
            sender.preflight()
        except PushProviderNotConfigured as error:
            print(_provider_refusal(error), file=sys.stderr)
            return 2

        # Lazy composition-root import; see tests/test_api_imports.py.
        from backend.api.idempotency import CleanupThrottle, cleanup_due
        from backend.heartbeat import write_heartbeat

        cleanup_throttle = CleanupThrottle()
        delivery_alert_memo = AlertMemo()
        delivery_alert_sender = LogAlertSender()

        def tick(instant: str) -> None:
            if is_delivery_paused(connection):
                _print_delivery_counts(DeliveryBatch(0, 0, 0, 0))
            else:
                _print_delivery_counts(
                    run_delivery_tick(
                        connection,
                        push=sender,
                        now=instant,
                        settings=notification_settings,
                    )
                )
            try:
                run_delivery_failure_alert_pass(
                    connection,
                    alert_settings,
                    now=instant,
                    sender=delivery_alert_sender,
                    memo=delivery_alert_memo,
                )
            except Exception as error:  # noqa: BLE001 - alert must not fail delivery
                logger.error(
                    "delivery failure alert pass failed: %s",
                    type(error).__name__,
                )
            # Housekeeping only: bounded and throttled, and it never
            # surfaces an error into the tick (NFR-REL-04/05).
            cleanup_due(
                connection,
                now=instant,
                throttle=cleanup_throttle,
                batch_limit=idempotency_settings.cleanup_batch,
            )
            write_heartbeat(
                database,
                process="deliver",
                timestamp=now(),
                interval_seconds=interval,
            )

        if once:
            try:
                tick(now())
            except Exception as error:  # noqa: BLE001 - report type only
                logger.error(
                    "delivery tick failed: %s", type(error).__name__
                )
                return 2
            return 0
        run_worker(
            connection,
            tick=tick,
            stop_event=_SleepingStop(sleep),
            interval_seconds=interval,
            backoff_min_seconds=worker_settings.backoff_min_seconds,
            backoff_max_seconds=worker_settings.backoff_max_seconds,
        )
        return 0
    finally:
        connection.close()


def _parse_import_groups_args(
    args: Sequence[str],
) -> tuple[str, str, bool] | None:
    database: str | None = None
    source_file: str | None = None
    confirm = False
    index = 0
    while index < len(args):
        option = args[index]
        if option in ("--db", "--file"):
            if index + 1 >= len(args):
                return None
            value = args[index + 1].strip()
            if value == "":
                return None
            if option == "--db":
                database = value
            else:
                source_file = value
            index += 2
            continue
        if option == "--confirm":
            confirm = True
            index += 1
            continue
        return None
    if database is None or source_file is None:
        return None
    return database, source_file, confirm


def _run_import_groups(args: Sequence[str], *, config: Config) -> int:
    parsed = _parse_import_groups_args(args)
    if parsed is None:
        print(_IMPORT_GROUPS_USAGE, file=sys.stderr)
        return 2
    database, source_file, confirm = parsed
    if not confirm and _is_production_path(config, database):
        print(
            "refusing to run import-groups against the production database path"
            f" configured in {PRODUCTION_DB_PATH_KEY} without --confirm",
            file=sys.stderr,
        )
        return 2
    try:
        setup_logging(config)
        sqlite_settings = load_sqlite_settings(config)
    except ConfigError as error:
        print(str(error), file=sys.stderr)
        return 2

    connection = connect(database, busy_timeout_ms=sqlite_settings.busy_timeout_ms)
    try:
        apply_migrations(connection)
        counts = import_groups_from_file(connection, Path(source_file))
    except (GroupImportError, OSError, sqlite3.Error) as error:
        print(f"import-groups failed: {error}", file=sys.stderr)
        return 2
    finally:
        connection.close()

    print(
        f"added={counts.added} unchanged={counts.unchanged}"
        f" conflicts={counts.conflicts}"
    )
    return 2 if counts.conflicts else 0


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _parse_serve_api_args(
    args: Sequence[str],
) -> tuple[str | None, int | None] | None:
    host: str | None = None
    port: int | None = None
    index = 0
    while index < len(args):
        option = args[index]
        if option in ("--host", "--port"):
            if index + 1 >= len(args):
                return None
            value = args[index + 1].strip()
            if value == "":
                return None
            if option == "--host":
                host = value
            else:
                try:
                    parsed = int(value)
                except ValueError:
                    return None
                if not 1 <= parsed <= 65535:
                    return None
                port = parsed
            index += 2
            continue
        return None
    return host, port


def _serve_with_uvicorn(app: object, host: str, port: int) -> None:
    from backend.api.server import run_server

    run_server(app, host=host, port=port)  # type: ignore[arg-type]


def _run_serve_api(
    args: Sequence[str],
    *,
    config: Config,
    serve: Callable[[object, str, int], None],
) -> int:
    """Serve the API without migrations, a worker or any printed secret."""
    parsed = _parse_serve_api_args(args)
    if parsed is None:
        print(_SERVE_API_USAGE, file=sys.stderr)
        return 2
    host_arg, port_arg = parsed
    try:
        setup_logging(config)
        api_settings = load_api_settings(config)
        sqlite_settings = load_sqlite_settings(config)
    except ConfigError as error:
        print(str(error), file=sys.stderr)
        return 2
    host = api_settings.host if host_arg is None else host_arg
    port = api_settings.port if port_arg is None else port_arg
    if host not in LOOPBACK_HOSTS and profile_environment(config) == ENVIRONMENT_TESTING:
        print("testing profiles must bind exclusively to loopback", file=sys.stderr)
        return 2
    if host not in LOOPBACK_HOSTS and not api_settings.allow_non_loopback:
        print(
            f"refusing to bind {host}: set {API_ALLOW_NON_LOOPBACK_KEY} to allow"
            " a non-loopback address",
            file=sys.stderr,
        )
        return 2
    production = config.get(PRODUCTION_DB_PATH_KEY)
    if production is None or production.strip() == "":
        print(
            f"{PRODUCTION_DB_PATH_KEY} is not set; serve-api needs the database"
            " path",
            file=sys.stderr,
        )
        return 2
    database = production.strip()
    if not Path(database).is_file():
        print(
            "database does not exist; apply migrations before serve-api",
            file=sys.stderr,
        )
        return 2
    def open_connection() -> sqlite3.Connection:
        return connect(
            database, busy_timeout_ms=sqlite_settings.busy_timeout_ms
        )

    try:
        from backend.api import ApiConfigurationError, create_app

        app = create_app(
            connection_factory=open_connection,
            now=_utc_now,
            config=config,
        )
    except (ConfigError, ApiConfigurationError) as error:
        print(str(error), file=sys.stderr)
        return 2
    try:
        with api_service_lock(database):
            if is_profile_config(config):
                verify_profile_database(config, Path(database), require_verifier=True)
            print(f"serving API on {host}:{port}")
            serve(app, host, port)
    except LifecycleError as error:
        print(f"serve-api refused: {error}", file=sys.stderr)
        return 2
    except ServiceAlreadyRunning:
        print(
            "serve-api is already running against this database",
            file=sys.stderr,
        )
        return 2
    except KeyboardInterrupt:
        return 0
    return 0


def _parse_export_args(args: Sequence[str]) -> tuple[str, str, bool] | None:
    database: str | None = None
    destination: str | None = None
    unmasked = False
    acknowledged = False
    index = 0
    while index < len(args):
        option = args[index]
        if option in ("--db", "--destination"):
            if index + 1 >= len(args):
                return None
            value = args[index + 1].strip()
            if value == "":
                return None
            if option == "--db":
                database = value
            else:
                destination = value
            index += 2
            continue
        if option == "--unmasked":
            unmasked = True
            index += 1
            continue
        if option == _UNMASKED_ACK:
            acknowledged = True
            index += 1
            continue
        return None
    if database is None or destination is None:
        return None
    if unmasked != acknowledged:
        return None
    return database, destination, not unmasked


def _run_export(args: Sequence[str], *, now: str) -> int:
    parsed = _parse_export_args(args)
    if parsed is None:
        print(_EXPORT_USAGE, file=sys.stderr)
        return 2
    database, destination, masked = parsed
    if not masked:
        print(
            "warning: unmasked export contains real personal data;"
            " keep the destination private",
            file=sys.stderr,
        )
    try:
        result = export_database(
            database,
            destination=Path(destination),
            masked=masked,
            exported_at=now,
        )
    except (ExportError, OSError, sqlite3.Error) as error:
        print(f"export failed: {error}", file=sys.stderr)
        return 1
    print(
        f"masked={result.masked} exported_at={result.exported_at}"
        f" destination={result.destination}"
    )
    for name, count in result.datasets:
        print(f"{name}: {count}")
    return 0


def _parse_cli_options(
    args: Sequence[str], *, values: frozenset[str], flags: frozenset[str] = frozenset()
) -> tuple[dict[str, str], frozenset[str]] | None:
    parsed_values: dict[str, str] = {}
    parsed_flags: set[str] = set()
    index = 0
    while index < len(args):
        option = args[index]
        if option in flags:
            if option in parsed_flags:
                return None
            parsed_flags.add(option)
            index += 1
            continue
        if option not in values or option in parsed_values or index + 1 >= len(args):
            return None
        value = args[index + 1].strip()
        if not value or value.startswith("--"):
            return None
        parsed_values[option] = value
        index += 2
    return parsed_values, frozenset(parsed_flags)


def _run_backup(args: Sequence[str], *, config: Config) -> int:
    parsed = _parse_cli_options(
        args, values=frozenset({"--dest", "--keep"}), flags=frozenset({"--dry-run"})
    )
    profile_path = config.get(ASEC_PROFILE_PATH_KEY)
    default_destination = config.get(ASEC_BACKUP_DIRECTORY_KEY) if profile_path else None
    if parsed is None or ("--dest" not in parsed[0] and not default_destination):
        print(
            "usage: python -m backend backup --dest <dir> [--keep N] [--dry-run]",
            file=sys.stderr,
        )
        return 2
    values, flags = parsed
    destination = values.get("--dest") or default_destination
    if destination is None:
        return 2
    if profile_path is not None and profile_path.strip() != "":
        if not Path(destination).is_absolute():
            destination = str(
                (Path(profile_path).resolve().parent / destination).resolve()
            )
    keep_text = values.get("--keep")
    raw_keep: int | None = None
    if keep_text is not None:
        try:
            raw_keep = int(keep_text)
        except ValueError:
            print("--keep must be a positive integer", file=sys.stderr)
            return 2
    database = config.get(PRODUCTION_DB_PATH_KEY)
    if database is None or not database.strip():
        print(f"backup requires {PRODUCTION_DB_PATH_KEY}", file=sys.stderr)
        return 2
    try:
        if profile_path:
            verify_profile_database(config, Path(database.strip()))
        result = backup_database(
            database.strip(), destination, keep=raw_keep, dry_run="--dry-run" in flags
        )
    except (BackupError, LifecycleError, OSError, sqlite3.Error) as error:
        print(f"backup failed: {error}", file=sys.stderr)
        return 1
    if result.path is not None:
        print(f"verified backup: {result.path}")
    for path in result.pruned:
        print(f"pruned: {path}")
    for path in result.would_prune:
        print(f"would prune: {path}")
    if result.path is None and not result.would_prune:
        print("no backup or prune action (dry-run)")
    return 0


def _run_cleanup(
    args: Sequence[str], *, config: Config, now: str
) -> int:
    parsed = _parse_cli_options(
        args,
        values=frozenset({"--db", "--backup-dir", "--export-dir"}),
        flags=frozenset({"--confirm-off-host-purged"}),
    )
    if parsed is None:
        print(
            "usage: python -m backend cleanup [--db <path>] [--backup-dir <dir>]"
            " [--export-dir <dir>] [--confirm-off-host-purged]",
            file=sys.stderr,
        )
        return 2
    values, flags = parsed
    database = values.get("--db") or config.get(PRODUCTION_DB_PATH_KEY)
    if database is None or not database.strip():
        print(f"cleanup requires --db or {PRODUCTION_DB_PATH_KEY}", file=sys.stderr)
        return 2
    try:
        setup_logging(config)
        retention = load_retention_settings(config)
        sqlite_settings = load_sqlite_settings(config)
        today = datetime.fromisoformat(now.replace("Z", "+00:00")).date()
        result = run_festival_cleanup(
            database.strip(),
            retention=retention,
            today=today,
            backup_dir=values.get("--backup-dir"),
            export_dir=values.get("--export-dir"),
            confirm_off_host_purged="--confirm-off-host-purged" in flags,
            busy_timeout_ms=sqlite_settings.busy_timeout_ms,
        )
    except (ConfigError, CleanupNotDueError, CleanupAlreadyRunning, CleanupError) as error:
        print(f"cleanup failed: {error}", file=sys.stderr)
        return 2
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"cleanup failed: {error}", file=sys.stderr)
        return 2
    unresolved = (
        ",".join(result.unresolved_locations)
        if result.unresolved_locations
        else "none"
    )
    print(
        f"completed={result.completed} deleted_rows={result.deleted_rows}"
        f" deleted_backups={result.deleted_backups}"
        f" deleted_exports={result.deleted_exports}"
        f" deleted_temp_files={result.deleted_temp_files}"
        f" unresolved={unresolved}"
    )
    return 0 if result.completed else 3


def _run_restore(args: Sequence[str]) -> int:
    parsed = _parse_cli_options(args, values=frozenset({"--from", "--to"}))
    if parsed is None or set(parsed[0]) != {"--from", "--to"}:
        print(
            "usage: python -m backend restore --from <backup> --to <new path>",
            file=sys.stderr,
        )
        return 2
    source, target = parsed[0]["--from"], parsed[0]["--to"]

    def ensure_legacy(candidate: Path) -> None:
        from contextlib import closing

        from backend.db.identity import IdentityError, read_identity

        with closing(sqlite3.connect(candidate.as_uri() + "?mode=ro", uri=True)) as db:
            try:
                if read_identity(db) is not None:
                    raise BackupError("managed backup requires --profile <profile> db-import")
            except IdentityError as error:
                raise BackupError("database identity is invalid") from error

    try:
        restored = restore_database(source, target, prepare=ensure_legacy)
    except (BackupError, OSError, sqlite3.Error) as error:
        print(f"restore failed: {error}", file=sys.stderr)
        return 1
    print(f"verified restore created: {restored}")
    print("Legacy copy created for offline inspection or managed adoption and import.")
    print("Keep the previous database and backup until the restored service is verified.")
    return 0


def _run_migrate(args: Sequence[str]) -> int:
    parsed = _parse_cli_options(
        args,
        values=frozenset({"--db", "--backup-dir"}),
        flags=frozenset({"--dry-run"}),
    )
    if parsed is None or set(parsed[0]) != {"--db", "--backup-dir"}:
        print(
            "usage: python -m backend migrate --db <path> --backup-dir <dir> [--dry-run]",
            file=sys.stderr,
        )
        return 2
    values, flags = parsed
    database, backup_dir = values["--db"], values["--backup-dir"]
    dry_run = "--dry-run" in flags
    try:
        if dry_run:
            connection = connect_readonly(database)
            try:
                pending = pending_migrations(connection)
            finally:
                connection.close()
            print("pending migrations:" if pending else "no pending migrations")
            for migration in pending:
                print(f"{migration.version}: {migration.name}")
            return 0
        backup = backup_database(database, backup_dir)
        if backup.path is None:
            raise BackupError("verified backup was not published")
        connection = connect(database)
        try:
            applied = apply_migrations(connection)
        finally:
            connection.close()
    except (BackupError, MigrationError, OSError, sqlite3.Error) as error:
        if not dry_run and "backup" in locals() and backup.path is not None:
            print(
                f"migration failed; verified backup retained at {backup.path}: {error}",
                file=sys.stderr,
            )
        else:
            print(f"migration failed: {error}", file=sys.stderr)
        return 1
    print(f"verified pre-migration backup: {backup.path}")
    print(f"applied migrations: {', '.join(map(str, applied)) if applied else 'none'}")
    return 0


def _parse_override_rows(value: str) -> frozenset[int] | None:
    """Parse comma-separated data row numbers (each an integer >= 2)."""
    rows: set[int] = set()
    for token in value.strip().split(","):
        item = token.strip()
        if not item or not item.isascii() or not item.isdigit():
            return None
        row = int(item)
        if row < 2:
            return None
        rows.add(row)
    return frozenset(rows)


def _parse_roster_check_args(
    args: Sequence[str],
) -> tuple[str, str | None, frozenset[int]] | None:
    csv_path: str | None = None
    database: str | None = None
    override_rows: set[int] = set()
    index = 0
    while index < len(args):
        option = args[index]
        if option == "--db":
            if index + 1 >= len(args):
                return None
            value = args[index + 1].strip()
            if value == "":
                return None
            database = value
            index += 2
            continue
        if option == ALLOW_ROUNDED_DISCORD_ID_FLAG:
            if index + 1 >= len(args):
                return None
            parsed_rows = _parse_override_rows(args[index + 1])
            if parsed_rows is None:
                return None
            override_rows.update(parsed_rows)
            index += 2
            continue
        if option.startswith("-") or csv_path is not None:
            return None
        csv_path = option
        index += 1
    if csv_path is None:
        return None
    return csv_path, database, frozenset(override_rows)


def _print_roster_report(report: RosterReport) -> None:
    """Print counts and one row/code line per issue; never a roster value."""
    print(format_preview(report))
    for issue in report.issues:
        print(f"row {issue.row}: {issue.code}")
    for override in report.overrides:
        print(f"override row {override.row}: {override.code}")


def _run_roster_check(args: Sequence[str]) -> int:
    parsed = _parse_roster_check_args(args)
    if parsed is None:
        print(_ROSTER_CHECK_USAGE, file=sys.stderr)
        return 2
    csv_arg, database_arg, override_rows = parsed
    try:
        csv_path = require_outside_repository(csv_arg, what="roster file")
        known = None
        if database_arg is not None:
            connection = open_read_only(database_arg)
            try:
                known = read_vertical_ids(connection)
            finally:
                connection.close()
        report = validate_roster(
            csv_path,
            known_vertical_ids=known,
            allow_rounded_discord_id_rows=override_rows,
        )
    except RosterError as error:
        print(f"roster-check failed: {error}", file=sys.stderr)
        return 2
    except sqlite3.Error:
        print(
            "roster-check failed: the database could not be read",
            file=sys.stderr,
        )
        return 2
    _print_roster_report(report)
    return 0 if report.ok else 2


def _parse_roster_load_args(
    args: Sequence[str],
) -> tuple[str, str, bool, bool, frozenset[int]] | None:
    csv_path: str | None = None
    database: str | None = None
    commit = False
    create_db = False
    override_rows: set[int] = set()
    index = 0
    while index < len(args):
        option = args[index]
        if option == "--db":
            if index + 1 >= len(args):
                return None
            value = args[index + 1].strip()
            if value == "":
                return None
            database = value
            index += 2
            continue
        if option == "--commit":
            commit = True
            index += 1
            continue
        if option == "--create-db":
            create_db = True
            index += 1
            continue
        if option == ALLOW_ROUNDED_DISCORD_ID_FLAG:
            if index + 1 >= len(args):
                return None
            parsed_rows = _parse_override_rows(args[index + 1])
            if parsed_rows is None:
                return None
            override_rows.update(parsed_rows)
            index += 2
            continue
        if option.startswith("-") or csv_path is not None:
            return None
        csv_path = option
        index += 1
    if csv_path is None or database is None:
        return None
    return csv_path, database, commit, create_db, frozenset(override_rows)


def _run_roster_load(args: Sequence[str], *, config: Config) -> int:
    parsed = _parse_roster_load_args(args)
    if parsed is None:
        print(_ROSTER_LOAD_USAGE, file=sys.stderr)
        return 2
    csv_arg, database_arg, commit, create_db, override_rows = parsed
    try:
        csv_path = require_outside_repository(csv_arg, what="roster file")
        database = require_outside_repository(database_arg, what="database")
        sqlite_settings = load_sqlite_settings(config)
    except (RosterError, ConfigError) as error:
        print(f"roster-load failed: {error}", file=sys.stderr)
        return 2

    print(f"database={database}")
    connection: sqlite3.Connection | None = None
    try:
        if commit:
            if not database.exists() and not create_db:
                print(
                    "roster-load failed: the database does not exist;"
                    " pass --create-db to create a new database",
                    file=sys.stderr,
                )
                return 2
            connection = connect(
                database, busy_timeout_ms=sqlite_settings.busy_timeout_ms
            )
            apply_migrations(connection)
        else:
            connection = open_read_only(database)
        known = read_vertical_ids(connection)
        report = validate_roster(
            csv_path,
            known_vertical_ids=known,
            allow_rounded_discord_id_rows=override_rows,
        )
        _print_roster_report(report)
        if not report.ok:
            return 2
        if not commit:
            print("mode=dry-run loaded=0")
            return 0
        loaded = apply_roster(
            connection, report.rows, overrides=report.overrides
        )
        print(f"mode=committed loaded={loaded}")
        return 0
    except RosterError as error:
        print(f"roster-load failed: {error}", file=sys.stderr)
        return 2
    except sqlite3.Error:
        print(
            "roster-load failed: the database rejected the load;"
            " nothing was written",
            file=sys.stderr,
        )
        return 2
    finally:
        if connection is not None:
            connection.close()


def _parse_roster_correct_args(
    args: Sequence[str],
) -> tuple[str, str, str | None, str, bool, bool, bool] | None:
    parsed = _parse_cli_options(
        args,
        values=frozenset(
            {"--db", "--roll-number", "--discord-user-id", "--reason"}
        ),
        flags=frozenset({"--commit", "--clear", ALLOW_ROUNDED_DISCORD_ID_FLAG}),
    )
    if parsed is None:
        return None
    values, flags = parsed
    clear = "--clear" in flags
    has_discord_id = "--discord-user-id" in values
    if clear == has_discord_id:
        return None
    if not {"--db", "--roll-number", "--reason"}.issubset(values):
        return None
    return (
        values["--db"],
        values["--roll-number"],
        values.get("--discord-user-id"),
        values["--reason"],
        "--commit" in flags,
        ALLOW_ROUNDED_DISCORD_ID_FLAG in flags,
        clear,
    )


def _run_roster_correct(
    args: Sequence[str], *, config: Config, now: str
) -> int:
    """Correct one person's Discord id; dry run unless ``--commit`` is given."""
    parsed = _parse_roster_correct_args(args)
    if parsed is None:
        print(_ROSTER_CORRECT_USAGE, file=sys.stderr)
        return 2
    (
        database_arg,
        roll_number,
        discord_user_id,
        reason,
        commit,
        allow_rounded,
        clear,
    ) = parsed
    try:
        database = require_outside_repository(database_arg, what="database")
        sqlite_settings = load_sqlite_settings(config)
    except (RosterError, ConfigError) as error:
        print(f"roster-correct failed: {error}", file=sys.stderr)
        return 2

    connection: sqlite3.Connection | None = None
    try:
        if commit:
            probe = open_read_only(database)
            try:
                pending = pending_migrations(probe)
            finally:
                probe.close()
            if pending:
                print(
                    "roster-correct failed: the database has pending migrations;"
                    " nothing was written",
                    file=sys.stderr,
                )
                print("pending migrations:", file=sys.stderr)
                for migration in pending:
                    print(
                        f"{migration.version}: {migration.name}",
                        file=sys.stderr,
                    )
                print(
                    "Take a backup, then run the explicit migrate command:"
                    " python -m backend migrate --db <database path>"
                    " --backup-dir <backup directory>",
                    file=sys.stderr,
                )
                return 2
            connection = connect(
                database, busy_timeout_ms=sqlite_settings.busy_timeout_ms
            )
        else:
            connection = open_read_only(database)
            pending = pending_migrations(connection)
            if pending:
                print("pending migrations:")
                for migration in pending:
                    print(f"{migration.version}: {migration.name}")
        if clear:
            result = clear_person_discord_id(
                connection,
                roll_number=roll_number,
                reason=reason,
                now=now,
                commit=commit,
            )
        else:
            result = correct_person_discord_id(
                connection,
                roll_number=roll_number,
                new_discord_user_id="" if discord_user_id is None else discord_user_id,
                reason=reason,
                now=now,
                commit=commit,
                allow_rounded_discord_id=allow_rounded,
            )
    except PersonCorrectionError as error:
        print(f"roster-correct failed: {error}", file=sys.stderr)
        return 2
    except (RosterError, MigrationError, ConfigError) as error:
        print(f"roster-correct failed: {error}", file=sys.stderr)
        return 2
    except sqlite3.Error:
        print(
            "roster-correct failed: the database could not complete the"
            " correction; nothing was written",
            file=sys.stderr,
        )
        return 2
    finally:
        if connection is not None:
            connection.close()

    if result.committed:
        line = (
            f"mode=committed category={result.category}"
            f" updated={result.updated}"
            f" sessions_revoked={result.sessions_revoked}"
            f" challenges_consumed={result.challenges_consumed}"
        )
    else:
        line = (
            f"mode=dry-run category={result.category}"
            f" updated={result.updated} would_update=1"
            f" sessions_to_revoke={result.sessions_revoked}"
            f" challenges_to_consume={result.challenges_consumed}"
        )
    if result.override_used:
        line += f" override={CORRECTION_ROUNDED_DISCORD_ID}"
    print(line)
    return 0


def _run_roster_correct_identity(
    args: Sequence[str], *, config: Config, now: str
) -> int:
    """Correct one person's name, roll number, or phone with audit."""
    parsed = _parse_cli_options(
        args,
        values=frozenset({"--db", "--roll-number", "--field", "--value", "--reason"}),
        flags=frozenset({"--commit"}),
    )
    if parsed is None:
        print(_ROSTER_CORRECT_IDENTITY_USAGE, file=sys.stderr)
        return 2
    values, flags = parsed
    if not {"--db", "--roll-number", "--field", "--value", "--reason"}.issubset(values):
        print(_ROSTER_CORRECT_IDENTITY_USAGE, file=sys.stderr)
        return 2
    commit = "--commit" in flags
    try:
        database = require_outside_repository(values["--db"], what="database")
        sqlite_settings = load_sqlite_settings(config)
    except (RosterError, ConfigError) as error:
        print(f"roster-correct-identity failed: {error}", file=sys.stderr)
        return 2

    print(f"database={database}")
    connection: sqlite3.Connection | None = None
    try:
        connection = (
            connect(database, busy_timeout_ms=sqlite_settings.busy_timeout_ms)
            if commit
            else open_read_only(database)
        )
        if commit:
            pending = pending_migrations(connection)
            if pending:
                print(
                    "roster-correct-identity failed: the database has pending"
                    " migrations; nothing was written",
                    file=sys.stderr,
                )
                return 2
        result = correct_person_identity(
            connection,
            roll_number=values["--roll-number"],
            field=values["--field"],
            new_value=values["--value"],
            reason=values["--reason"],
            now=now,
            commit=commit,
        )
    except (PersonCorrectionError, RosterError, MigrationError, ConfigError) as error:
        print(f"roster-correct-identity failed: {error}", file=sys.stderr)
        return 2
    except sqlite3.Error:
        print(
            "roster-correct-identity failed: the database could not complete"
            " the correction; nothing was written",
            file=sys.stderr,
        )
        return 2
    finally:
        if connection is not None:
            connection.close()

    mode = "committed" if result.committed else "dry-run"
    print(
        f"mode={mode} action={result.action} updated={result.updated}"
        f" sessions_revoked={result.sessions_revoked}"
        f" challenges_consumed={result.challenges_consumed}"
    )
    return 0


def _run_roster_leader(
    args: Sequence[str], *, replace: bool, config: Config, now: str
) -> int:
    """Add or replace a leader (Admin/FC/FCO/Head/AH) with audit."""
    cmd = "roster-replace-leader" if replace else "roster-add-leader"
    usage = _ROSTER_REPLACE_LEADER_USAGE if replace else _ROSTER_ADD_LEADER_USAGE
    required = {"--db", "--role", "--name", "--roll-number", "--reason"}
    if replace:
        required.add("--replace-roll-number")
    allowed = required | {"--phone", "--verticals", "--reports-to"}
    parsed = _parse_cli_options(
        args,
        values=frozenset(allowed),
        flags=frozenset({"--commit"}),
    )
    if parsed is None:
        print(usage, file=sys.stderr)
        return 2
    values, flags = parsed
    if not required.issubset(values):
        print(usage, file=sys.stderr)
        return 2
    commit = "--commit" in flags
    raw_verticals = values.get("--verticals", "")
    vertical_ids: list[int] = []
    for token in raw_verticals.split(";"):
        item = token.strip()
        if not item:
            continue
        try:
            vid = int(item)
        except ValueError:
            print(f"{cmd} failed: BAD_VERTICAL", file=sys.stderr)
            return 2
        if vid < 1:
            print(f"{cmd} failed: BAD_VERTICAL", file=sys.stderr)
            return 2
        if vid not in vertical_ids:
            vertical_ids.append(vid)
    try:
        database = require_outside_repository(values["--db"], what="database")
        sqlite_settings = load_sqlite_settings(config)
    except (RosterError, ConfigError) as error:
        print(f"{cmd} failed: {error}", file=sys.stderr)
        return 2

    print(f"database={database}")
    connection: sqlite3.Connection | None = None
    try:
        connection = (
            connect(database, busy_timeout_ms=sqlite_settings.busy_timeout_ms)
            if commit
            else open_read_only(database)
        )
        if commit:
            pending = pending_migrations(connection)
            if pending:
                print(
                    f"{cmd} failed: the database has pending migrations;"
                    " nothing was written",
                    file=sys.stderr,
                )
                return 2
        result = add_or_replace_leader(
            connection,
            role=values["--role"],
            name=values["--name"],
            roll_number=values["--roll-number"],
            phone=values.get("--phone"),
            vertical_ids=tuple(vertical_ids),
            reports_to_roll_number=values.get("--reports-to"),
            replace_roll_number=values.get("--replace-roll-number") if replace else None,
            reason=values["--reason"],
            now=now,
            commit=commit,
        )
    except (PersonCorrectionError, RosterError, MigrationError, ConfigError) as error:
        print(f"{cmd} failed: {error}", file=sys.stderr)
        return 2
    except sqlite3.Error:
        print(
            f"{cmd} failed: the database could not complete the operation;"
            " nothing was written",
            file=sys.stderr,
        )
        return 2
    finally:
        if connection is not None:
            connection.close()

    mode = "committed" if result.committed else "dry-run"
    print(
        f"mode={mode} action={result.action} updated={result.updated}"
        f" sessions_revoked={result.sessions_revoked}"
        f" challenges_consumed={result.challenges_consumed}"
        f" reports_repointed={result.reports_repointed}"
    )
    return 0


def _parse_vertical_load_args(
    args: Sequence[str],
) -> tuple[str, str, bool, bool] | None:
    csv_path: str | None = None
    database: str | None = None
    commit = False
    create_db = False
    index = 0
    while index < len(args):
        option = args[index]
        if option == "--db":
            if index + 1 >= len(args):
                return None
            value = args[index + 1].strip()
            if value == "":
                return None
            database = value
            index += 2
            continue
        if option == "--commit":
            commit = True
            index += 1
            continue
        if option == "--create-db":
            create_db = True
            index += 1
            continue
        if option.startswith("-") or csv_path is not None:
            return None
        csv_path = option
        index += 1
    if csv_path is None or database is None:
        return None
    return csv_path, database, commit, create_db


def _run_vertical_load(args: Sequence[str], *, config: Config) -> int:
    """Validate an ``id,name`` CSV; write only with ``--commit``."""
    parsed = _parse_vertical_load_args(args)
    if parsed is None:
        print(_VERTICAL_LOAD_USAGE, file=sys.stderr)
        return 2
    csv_arg, database_arg, commit, create_db = parsed
    try:
        csv_path = require_outside_repository(csv_arg, what="vertical file")
        database = require_outside_repository(database_arg, what="database")
        sqlite_settings = load_sqlite_settings(config)
    except (RosterError, ConfigError) as error:
        print(f"vertical-load failed: {error}", file=sys.stderr)
        return 2

    print(f"database={database}")
    connection: sqlite3.Connection | None = None
    try:
        if commit:
            if not database.exists() and not create_db:
                print(
                    "vertical-load failed: the database does not exist;"
                    " pass --create-db to create a new database",
                    file=sys.stderr,
                )
                return 2
            connection = connect(
                database, busy_timeout_ms=sqlite_settings.busy_timeout_ms
            )
            apply_migrations(connection)
        else:
            connection = open_read_only(database)
        existing_ids, existing_names = read_existing_verticals(connection)
        report = validate_verticals(
            csv_path,
            existing_ids=existing_ids,
            existing_names=existing_names,
        )
        print(format_vertical_preview(report))
        for issue in report.issues:
            print(f"row {issue.row}: {issue.code}")
        if not report.ok:
            return 2
        if not commit:
            print("mode=dry-run loaded=0")
            return 0
        loaded = apply_verticals(connection, report.rows)
        print(f"mode=committed loaded={loaded}")
        return 0
    except (VerticalError, RosterError) as error:
        print(f"vertical-load failed: {error}", file=sys.stderr)
        return 2
    except sqlite3.Error:
        print(
            "vertical-load failed: the database rejected the load;"
            " nothing was written",
            file=sys.stderr,
        )
        return 2
    finally:
        if connection is not None:
            connection.close()


def _parse_seed_fake_args(
    args: Sequence[str],
) -> tuple[str, int] | None:
    database: str | None = None
    people = DEFAULT_FAKE_PEOPLE
    index = 0
    while index < len(args):
        option = args[index]
        if option in ("--db", "--people"):
            if index + 1 >= len(args):
                return None
            value = args[index + 1].strip()
            if value == "":
                return None
            if option == "--db":
                database = value
            else:
                try:
                    people = int(value)
                except ValueError:
                    return None
            index += 2
            continue
        return None
    if database is None:
        return None
    return database, people


def _run_seed_fake(args: Sequence[str], *, config: Config) -> int:
    parsed = _parse_seed_fake_args(args)
    if parsed is None:
        print(_SEED_FAKE_USAGE, file=sys.stderr)
        return 2
    database_arg, people = parsed
    try:
        if load_production_flag(config):
            raise RosterError("seed-fake is disabled in production")
        database = require_outside_repository(database_arg, what="database")
        report = seed_fake(database, people=people)
    except RosterError as error:
        print(f"seed-fake failed: {error}", file=sys.stderr)
        return 2
    except (ConfigError, OSError, sqlite3.Error):
        print(
            "seed-fake failed: the database could not be created",
            file=sys.stderr,
        )
        return 2
    print(f"seeded={len(report.rows)} people={people}")
    for role in VALID_ROLES:
        rolls = [
            row.roll_number
            for row in report.rows
            if row.role == role and row.active
        ]
        if rolls or role in {"FC", "FCO"}:
            print(f"{role}: {', '.join(rolls) if rolls else 'none'}")
    inactive = [row.roll_number for row in report.rows if not row.active]
    if inactive:
        print(f"Inactive: {', '.join(inactive)}")
    return 0


def _parse_demo_pipeline_args(args: Sequence[str]) -> str | None:
    if len(args) != 2 or args[0] != "--db":
        return None
    database = args[1].strip()
    return None if database == "" else database


def _run_demo_pipeline(args: Sequence[str], *, config: Config) -> int:
    """Run the one-command demo; it writes only to the requested new path."""
    database = _parse_demo_pipeline_args(args)
    if database is None:
        print(_DEMO_PIPELINE_USAGE, file=sys.stderr)
        return 2
    from backend.demo import DemoError, run_demo

    try:
        run_demo(database, config=config, out=sys.stdout)
    except DemoError as error:
        print(str(error), file=sys.stderr)
        return 2
    except (ConfigError, OSError, sqlite3.Error) as error:
        print(f"demo-pipeline failed: {error}", file=sys.stderr)
        return 2
    return 0


def _run_deployment_init(args: Sequence[str]) -> int:
    parsed = _parse_cli_options(
        args, values=frozenset({"--root", "--id"})
    )
    if parsed is None or set(parsed[0]) != {"--root", "--id"}:
        print(_DEPLOYMENT_INIT_USAGE, file=sys.stderr)
        return 2
    values, _flags = parsed
    try:
        created = init_deployment(values["--root"], values["--id"])
    except DeploymentError as error:
        print(f"deployment-init failed: {error}", file=sys.stderr)
        return 2
    except OSError:
        print("deployment-init failed: files could not be written", file=sys.stderr)
        return 1
    print(f"deployment-init: created {len(created)} path(s)")
    for path in created:
        print(f"  {path}")
    print(
        "Next: fill profile values, place public/shared Firebase files outside"
        " the repository, fill secrets.env, then run db-init and doctor."
    )
    return 0


def _run_db_init(args: Sequence[str], *, profile: Any) -> int:
    parsed = _parse_cli_options(args, values=frozenset(), flags=frozenset({"--adopt-legacy"}))
    if parsed is None or parsed[0]:
        print(_DB_INIT_USAGE, file=sys.stderr)
        return 2
    adopt = "--adopt-legacy" in parsed[1]
    try:
        result = init_database(profile, adopt_legacy=adopt)
    except LifecycleError as error:
        print(f"db-init failed: {error}", file=sys.stderr)
        return 1
    print(f"database={result.database}")
    print(
        f"edition_id={result.edition_id} environment={result.environment}"
        f" provenance={result.provenance}"
    )
    print(f"instance_id={result.instance_id}")
    print(
        "migrations="
        + (",".join(map(str, result.applied)) if result.applied else "none")
    )
    if result.backup_path is not None:
        print(f"verified_backup={result.backup_path}")
    return 0


def _run_db_status(args: Sequence[str], *, profile: Any) -> int:
    if list(args) != []:
        print(_DB_STATUS_USAGE, file=sys.stderr)
        return 2
    ok, details = database_status(profile)
    print(f"database={details.get('database')}")
    print(f"exists={'yes' if details.get('exists') else 'no'}")
    if not details.get("exists"):
        return 1
    print(f"schema_current={'yes' if details.get('schema_current') else 'no'}")
    print(f"pending_migrations={details.get('pending_migrations', -1)}")
    identity = details.get("identity")
    if isinstance(identity, dict):
        print(
            f"edition_id={identity['edition_id']}"
            f" environment={identity['environment']}"
            f" provenance={identity['provenance']}"
        )
        print(f"instance_id={identity['instance_id']}")
    else:
        print("identity=missing")
    print(f"matches_profile={'yes' if details.get('matches_profile') else 'no'}")
    if details.get("mismatch"):
        print(f"mismatch={details['mismatch']}")
    paused = details.get("delivery_paused")
    if paused is None:
        print("delivery_paused=unknown")
    else:
        print(f"delivery_paused={'yes' if paused else 'no'}")
    return 0 if ok else 1


def _run_db_import(args: Sequence[str], *, profile: Any) -> int:
    parsed = _parse_cli_options(
        args, values=frozenset({"--from", "--to"})
    )
    if parsed is None or set(parsed[0]) != {"--from", "--to"} or parsed[1]:
        print(_DB_IMPORT_USAGE, file=sys.stderr)
        return 2
    values, _flags = parsed
    source = Path(values["--from"])
    if not source.is_absolute():
        source = profile.root / source
    destination = Path(values["--to"])
    if not destination.is_absolute():
        destination = profile.root / destination
    try:
        result = import_database(
            profile,
            source=source.resolve(),
            destination=destination.resolve(),
        )
    except LifecycleError as error:
        print(f"db-import failed: {error}", file=sys.stderr)
        return 1
    print(f"destination={result.destination}")
    print(
        f"edition_id={result.edition_id} environment={result.environment}"
        f" provenance={result.provenance}"
    )
    print(
        f"sessions_revoked={result.sessions_revoked}"
        f" endpoints_deactivated={result.endpoints_deactivated}"
        f" oauth_states_consumed={result.oauth_states_consumed}"
        f" otp_challenges_consumed={result.otp_challenges_consumed}"
    )
    print(
        "delivery_paused=yes"
        if result.delivery_paused
        else "delivery_paused=no"
    )
    print(
        "Review the restored data, then update the profile database.path"
        " and resume delivery only after approval."
    )
    return 0


def _run_db_reset(args: Sequence[str], *, profile: Any) -> int:
    parsed = _parse_cli_options(args, values=frozenset({"--confirm"}))
    if parsed is None or set(parsed[0]) != {"--confirm"} or parsed[1]:
        print(_DB_RESET_USAGE, file=sys.stderr)
        return 2
    try:
        result = reset_testing_database(
            profile, confirm=parsed[0]["--confirm"]
        )
    except LifecycleError as error:
        print(f"db-reset failed: {error}", file=sys.stderr)
        return 1
    print(f"reset database={result.database}")
    print(
        f"edition_id={result.edition_id} instance_id={result.instance_id}"
        f" people={result.people}"
    )
    print("delivery_paused=no")
    return 0


def _run_test_setup(args: Sequence[str]) -> int:
    from backend.testing_env import TestSetupError, run_test_setup

    parsed = _parse_cli_options(
        args,
        values=frozenset({"--root"}),
        flags=frozenset({"--reset"}),
    )
    if parsed is None or set(parsed[0]) != {"--root"}:
        print(_TEST_SETUP_USAGE, file=sys.stderr)
        return 2
    values, flags = parsed
    try:
        instructions = run_test_setup(
            values["--root"], reset="--reset" in flags
        )
    except TestSetupError as error:
        print(f"test-setup failed: {error}", file=sys.stderr)
        return 2
    for line in instructions:
        print(line)
    return 0


def main(
    argv: Sequence[str] | None = None,
    *,
    config: Config | None = None,
    transport: Transport | None = None,
    sleep: Callable[[float], None] | None = None,
    now: Callable[[], str] | None = None,
    serve_api: Callable[[object, str, int], None] | None = None,
    push_sender_factory: Callable[[Config], Any] | None = None,
) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    profile: Any = None
    profile_path: str | None = None
    if args and args[0] == "--profile":
        if len(args) < 3 or args[1].startswith("--") or args[1].strip() == "":
            print(
                "usage: python -m backend --profile <deployment.toml> <command>",
                file=sys.stderr,
            )
            return 2
        profile_path = args[1]
        args = args[2:]
        if args and args[0] == "doctor":
            if len(args) != 1:
                print(_DOCTOR_USAGE, file=sys.stderr)
                return 2
            return run_doctor(profile_path)
        try:
            profile = load_deployment_profile(profile_path)
        except (DeploymentError, ConfigError) as error:
            print(f"deployment profile error: {error}", file=sys.stderr)
            return 2
        config = profile.config
    elif args and args[0] == "doctor":
        if len(args) == 3 and args[1] == "--profile":
            return run_doctor(args[2])
        print(_DOCTOR_USAGE, file=sys.stderr)
        return 2
    if args == ["--version"]:
        print(__version__)
        return 0
    if args and args[0] == "deployment-init":
        return _run_deployment_init(args[1:])
    if args and args[0] == "test-setup":
        return _run_test_setup(args[1:])
    if args and args[0] == "db-init":
        if profile is None:
            print(_DB_INIT_USAGE, file=sys.stderr)
            return 2
        return _run_db_init(args[1:], profile=profile)
    if args and args[0] == "db-status":
        if profile is None:
            print(_DB_STATUS_USAGE, file=sys.stderr)
            return 2
        return _run_db_status(args[1:], profile=profile)
    if args and args[0] == "db-import":
        if profile is None:
            print(_DB_IMPORT_USAGE, file=sys.stderr)
            return 2
        return _run_db_import(args[1:], profile=profile)
    if args and args[0] == "db-reset":
        if profile is None:
            print(_DB_RESET_USAGE, file=sys.stderr)
            return 2
        return _run_db_reset(args[1:], profile=profile)
    if args and args[0] == "android-config":
        if profile is None or len(args) != 3 or args[1] != "--to":
            print("usage: python -m backend --profile <profile> android-config --to <file>",
                  file=sys.stderr)
            return 2
        from backend.android_config import export_android_config
        from backend.db.identity import IdentityError

        try:
            export_android_config(profile, Path(args[2]))
        except (LifecycleError, IdentityError, ValueError) as error:
            print(f"Android config refused: {error}", file=sys.stderr)
            return 2
        except (OSError, sqlite3.Error):
            print("Android config could not be exported to a new file", file=sys.stderr)
            return 2
        print("Exported public Android settings")
        return 0
    if args and args[0] == "discord-smoke":
        return _run_discord_smoke(
            args[1:],
            config=load_config() if config is None else config,
            transport=transport,
        )
    if args and args[0] == "run-live":
        if profile is not None:
            print(
                "run-live is disabled in managed deployment profiles: the AI"
                " layer and live Discord ingestion are dormant in the MVP"
                " deployment",
                file=sys.stderr,
            )
            return 2
        return _run_live(
            args[1:],
            config=load_config() if config is None else config,
            transport=transport,
            sleep=time.sleep if sleep is None else sleep,
            now=_utc_now if now is None else now,
        )
    if args and args[0] == "deliver":
        return _run_deliver(
            args[1:],
            config=load_config() if config is None else config,
            sleep=time.sleep if sleep is None else sleep,
            now=_utc_now if now is None else now,
            push_sender_factory=push_sender_factory,
        )
    if args and args[0] == "import-groups":
        return _run_import_groups(
            args[1:], config=load_config() if config is None else config
        )
    if args and args[0] == "roster-check":
        return _run_roster_check(args[1:])
    if args and args[0] == "roster-load":
        return _run_roster_load(
            args[1:], config=load_config() if config is None else config
        )
    if args and args[0] == "roster-correct":
        return _run_roster_correct(
            args[1:],
            config=load_config() if config is None else config,
            now=(_utc_now if now is None else now)(),
        )
    if args and args[0] == "roster-correct-identity":
        return _run_roster_correct_identity(
            args[1:],
            config=load_config() if config is None else config,
            now=(_utc_now if now is None else now)(),
        )
    if args and args[0] == "roster-add-leader":
        return _run_roster_leader(
            args[1:],
            replace=False,
            config=load_config() if config is None else config,
            now=(_utc_now if now is None else now)(),
        )
    if args and args[0] == "roster-replace-leader":
        return _run_roster_leader(
            args[1:],
            replace=True,
            config=load_config() if config is None else config,
            now=(_utc_now if now is None else now)(),
        )
    if args and args[0] == "vertical-load":
        return _run_vertical_load(
            args[1:], config=load_config() if config is None else config
        )
    if args and args[0] == "seed-fake":
        return _run_seed_fake(
            args[1:], config=load_config() if config is None else config
        )
    if args and args[0] == "demo-pipeline":
        return _run_demo_pipeline(
            args[1:], config=load_config() if config is None else config
        )
    if args and args[0] == "serve-api":
        return _run_serve_api(
            args[1:],
            config=load_config() if config is None else config,
            serve=_serve_with_uvicorn if serve_api is None else serve_api,
        )
    if args and args[0] == "export":
        return _run_export(
            args[1:], now=(_utc_now if now is None else now)()
        )
    if args and args[0] == "backup":
        return _run_backup(args[1:], config=load_config() if config is None else config)
    if args and args[0] == "cleanup":
        return _run_cleanup(
            args[1:],
            config=load_config() if config is None else config,
            now=(_utc_now if now is None else now)(),
        )
    if args and args[0] == "restore":
        return _run_restore(args[1:])
    if args and args[0] == "migrate":
        return _run_migrate(args[1:])
    if args and args[0] == "openapi":
        return _run_openapi(args[1:])
    print(
        "ASEC backend. Use --version, --profile <deployment.toml>,"
        " 'deployment-init', 'test-setup', 'doctor', 'db-init', 'db-status',"
        " 'db-import', 'db-reset', 'serve-api', 'deliver', 'backup',"
        " 'restore', 'migrate', 'roster-check', 'roster-load',"
        " 'roster-correct', 'vertical-load', 'export', 'openapi' or"
        " 'discord-smoke'.",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
