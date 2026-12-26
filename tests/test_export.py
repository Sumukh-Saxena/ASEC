"""Masked local exports and the ``export`` CLI (D3, owner decision D).

The export covers the domain record set, masks text by default with
:func:`backend.masking.mask_pii`, never includes login credentials or push
tokens, and writes local files only. The database is opened read-only.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from backend.__main__ import main
from backend.db.connection import connect
from backend.export import ExportError, export_database
from backend.masking import EMAIL_PLACEHOLDER, PHONE_PLACEHOLDER, ROLL_NO_PLACEHOLDER
from tests.api_fixtures import (
    NOW,
    assign,
    make_approval,
    make_notification,
    make_proposal,
    make_task,
    seed_database,
    seed_world,
)

PHONE = "+919876543210"
EMAIL = "synthetic.person@example.com"
ROLL = "B25CS1044"
#: The repository root, derived the same way the export guard derives it.
REPO_ROOT = Path(__file__).resolve().parents[1]
#: A 64-character synthetic request hash (0025 requires exactly 64 chars).
SECRET_HASH = "SECRET-HASH-" + "0" * 52


def _database(tmp_path: Path) -> Path:
    database = tmp_path / "source.db"
    seed_database(database)
    seed_world(database)
    task = make_task(database, creator_id=3, description=f"Call {PHONE} or {EMAIL}")
    assign(database, task, 4, agreement="ACCEPTED", work_status="IN_PROGRESS")
    proposal = make_proposal(
        database, sender_person_id=3, description=f"Roll {ROLL} needs a room"
    )
    make_approval(
        database,
        make_task(database, creator_id=3, approval_state="PENDING"),
        requested_by=3,
        recipients=(3,),
        message=f"Mail {EMAIL}",
    )
    make_notification(database, task_id=task, dedupe_key="export-1")
    connection = connect(database)
    try:
        connection.execute(
            "UPDATE person SET phone = ?, name = ? WHERE id = 4",
            (PHONE, f"Volunteer {EMAIL}"),
        )
        connection.execute(
            "INSERT INTO auth_session (person_id, token_hash, issued_at,"
            " expires_at) VALUES (1, 'SECRET-TOKEN-HASH', ?, ?)",
            (NOW, NOW),
        )
        connection.execute(
            "INSERT INTO otp_challenge (person_id, code_salt, code_hash,"
            " created_at, expires_at) VALUES (1, 'SECRET-SALT', 'SECRET-CODE-HASH',"
            " ?, ?)",
            (NOW, NOW),
        )
        connection.execute(
            "INSERT INTO idempotency_key (person_id, route_key, key, request_hash,"
            " response_status, response_body, created_at, expires_at)"
            " VALUES (1, 'TASK_CLAIM', 'SECRET-IDEMPOTENCY-KEY', ?,"
            " 200, 'SECRET-RESPONSE-BODY', ?, ?)",
            (SECRET_HASH, NOW, NOW),
        )
        connection.execute(
            "INSERT INTO push_endpoint (person_id, provider, token, active,"
            " created_at) VALUES (4, 'FCM', 'SECRET-PUSH-TOKEN', 1, ?)",
            (NOW,),
        )
        connection.execute(
            "UPDATE proposal SET description = ? WHERE id = ?",
            (f"Roll {ROLL} needs a room", proposal),
        )
    finally:
        connection.close()
    return database


def _all_text(destination: Path) -> str:
    return "\n".join(
        path.read_text(encoding="utf-8")
        for path in sorted(destination.iterdir())
        if path.is_file()
    )


def test_masked_export_writes_jsonl_files_and_a_manifest(tmp_path: Path) -> None:
    database = _database(tmp_path)
    destination = tmp_path / "export-masked"

    result = export_database(
        database, destination=destination, masked=True, exported_at=NOW
    )

    assert result.masked is True
    assert result.exported_at == NOW
    names = {name for name, _count in result.datasets}
    assert {"persons", "source_messages", "proposals", "tasks", "notifications"} <= names
    manifest = json.loads((destination / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["masked"] is True
    assert manifest["exported_at"] == NOW
    assert dict(result.datasets) == manifest["datasets"]
    for name, count in result.datasets:
        lines = (destination / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()
        assert len(lines) == count
        for line in lines:
            assert isinstance(json.loads(line), dict)


def test_export_covers_every_domain_table_and_column(tmp_path: Path) -> None:
    """D2: new domain tables/columns must not be silently dropped from export."""
    import re

    from backend import export as export_module
    from backend.db.migrations import apply_migrations

    database = tmp_path / "schema.db"
    connection = connect(database)
    try:
        apply_migrations(connection)
        excluded = {
            "auth_attempt",
            "auth_session",
            "auth_source_attempt",
            "idempotency_key",
            "otp_challenge",
            "push_endpoint",
            "discord_oauth_state",
            "discord_interaction",
            "schema_migrations",
            "deployment_identity",  # preserved in backups, not festival domain data
        }
        tables = {
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
            if not str(row[0]).startswith("sqlite_")
        }
        exported_tables: set[str] = set()
        for dataset in export_module._DATASETS:
            match = re.search(r"\bFROM\s+([A-Za-z_][A-Za-z0-9_]*)", dataset.sql)
            assert match is not None, dataset.name
            table = match.group(1)
            exported_tables.add(table)
            selected = {
                str(column[0])
                for column in connection.execute(dataset.sql).description or ()
            }
            all_columns = {
                str(row[1])
                for row in connection.execute(f"PRAGMA table_info({table})")
            }
            omitted = all_columns - selected
            if table == "person":
                assert omitted == {"roll_number"}
            else:
                assert not omitted, f"{dataset.name} omits {sorted(omitted)}"
        assert exported_tables == tables - excluded
    finally:
        connection.close()


def test_new_domain_rows_are_exported_and_masked(tmp_path: Path) -> None:
    database = _database(tmp_path)
    connection = connect(database)
    try:
        with connection:
            connection.execute(
                "UPDATE person SET google_uid = ?, google_display_name = ? WHERE id = 4",
                ("synthetic-google-uid-4", f"Volunteer {EMAIL}"),
            )
            festival = connection.execute(
                "INSERT INTO task (origin, task_type, creator_id, description,"
                " assignment_mode, created_at, updated_at)"
                " VALUES ('MANUAL', 'FESTIVAL', 2, ?, 'EXPLICIT', ?, ?)",
                (f"Call {PHONE}", NOW, NOW),
            )
            festival_task_id = int(festival.lastrowid or 0)
            connection.execute(
                "UPDATE task_assignee SET assigned_by_person_id = 2"
            )
            announcement = connection.execute(
                "INSERT INTO announcement (proposal_id, accepted_by, accepted_at,"
                " audience_type, audience_vertical_id, audience_ah_person_id, content)"
                " VALUES (NULL, 2, ?, 'FCFCO', NULL, NULL, ?)",
                (NOW, f"Mail {EMAIL}"),
            )
            connection.execute(
                "INSERT INTO announcement_audience_vertical (announcement_id, vertical_id)"
                " VALUES (?, 1)",
                (announcement.lastrowid,),
            )
            connection.execute(
                "INSERT INTO notification (event_type, recipient_person_id, dedupe_key,"
                " task_id, created_at) VALUES ('FESTIVAL_TASK_ASSIGNED', 4,"
                " 'export-festival-1', ?, ?)",
                (festival_task_id, NOW),
            )
            connection.execute(
                "INSERT INTO vertical_leave_request (person_id, vertical_id, manager_id,"
                " status, reason, requested_at)"
                " VALUES (4, 1, 3, 'PENDING', ?, ?)",
                (f"Contact {PHONE}", NOW),
            )
    finally:
        connection.close()
    destination = tmp_path / "export-new-tables"

    export_database(database, destination=destination, masked=True, exported_at=NOW)

    text = _all_text(destination)
    assert PHONE not in text
    assert EMAIL not in text
    assert "[PHONE]" in text
    assert "[EMAIL]" in text
    persons = [
        json.loads(line)
        for line in (destination / "persons.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    volunteer = next(person for person in persons if person["id"] == 4)
    assert volunteer["google_uid"] == "synthetic-google-uid-4"
    assert volunteer["google_display_name"] == f"Volunteer {EMAIL_PLACEHOLDER}"
    manifest = json.loads((destination / "manifest.json").read_text(encoding="utf-8"))
    names = set(manifest["datasets"])
    assert {
        "announcement_audience_verticals",
        "consent_records",
        "fco_ah_contact_lookups",
        "tasks",
        "task_history",
        "task_delegations",
        "task_delegation_history",
        "person_corrections",
        "roster_admin_audit",
        "roster_override_audit",
        "task_escalations",
        "task_escalation_actions",
    } <= names
    assignees = json.loads(
        (destination / "task_assignees.jsonl").read_text(encoding="utf-8").splitlines()[0]
    )
    assert assignees["assigned_by_person_id"] == 2
    announcement_row = json.loads(
        (destination / "announcements.jsonl").read_text(encoding="utf-8").splitlines()[0]
    )
    assert announcement_row["content"] == "Mail [EMAIL]"
    notification_rows = [
        json.loads(line)
        for line in (destination / "notifications.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    notification_row = next(
        row for row in notification_rows if row["dedupe_key"] == "export-festival-1"
    )
    assert notification_row["task_id"] == festival_task_id
    leave_request_rows = [
        json.loads(line)
        for line in (destination / "leave_requests.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    assert leave_request_rows[0]["reason"] == "Contact [PHONE]"
    assert notification_row["task_history_id"] is None


def test_masked_export_preserves_json_structure_and_masks_nested_values(
    tmp_path: Path,
) -> None:
    """JSON-valued columns export as JSON structures with recursive masking."""
    database = _database(tmp_path)
    connection = connect(database)
    try:
        with connection:
            message_id = int(
                connection.execute(
                    "SELECT MIN(id) FROM source_message"
                ).fetchone()[0]
            )
            connection.execute(
                "UPDATE source_message SET raw_metadata = ? WHERE id = ?",
                (
                    json.dumps(
                        {
                            "author": {"email": EMAIL},
                            "phones": [PHONE, None],
                            "count": 2,
                            "active": True,
                        }
                    ),
                    message_id,
                ),
            )
            connection.execute(
                "UPDATE bucket SET parameters_used = ? WHERE id = 1",
                (json.dumps({"nested": {"roll": ROLL}, "empty": None}),),
            )
            connection.execute(
                "INSERT INTO replay_batch (source, file_sha256, time_zone,"
                " started_at, outcome, counts_json)"
                " VALUES ('synthetic', 'synthetic-sha', 'UTC', ?, 'OK', ?)",
                (NOW, '{"broken": "' + PHONE),
            )
            run_id = connection.execute(
                "INSERT INTO evaluation_run (function, model_id, model_version,"
                " prompt_version, dataset_sha256, case_count, started_at,"
                " metrics_json) VALUES ('RELEVANCE', 'm', '1', 'p1', 'ds', 1,"
                " ?, ?)",
                (NOW, json.dumps({"by_vertical": {"PR": {"accuracy": 1.0}}}),),
            ).lastrowid
            connection.execute(
                "INSERT INTO evaluation_case_result (run_id, case_id,"
                " expected_json, predicted_json, correct)"
                " VALUES (?, 'case-1', ?, NULL, 1)",
                (
                    run_id,
                    json.dumps(["ok", {"email": EMAIL}, 7, None]),
                ),
            )
    finally:
        connection.close()
    destination = tmp_path / "export-json"

    export_database(database, destination=destination, masked=True, exported_at=NOW)

    messages = [
        json.loads(line)
        for line in (destination / "source_messages.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    message = next(row for row in messages if row["id"] == message_id)
    assert message["raw_metadata"] == {
        "author": {"email": "[EMAIL]"},
        "phones": ["[PHONE]", None],
        "count": 2,
        "active": True,
    }
    buckets = [
        json.loads(line)
        for line in (destination / "buckets.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    assert buckets[0]["parameters_used"] == {
        "nested": {"roll": "[ROLL_NO]"},
        "empty": None,
    }
    replay = json.loads(
        (destination / "replay_batches.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()[0]
    )
    assert isinstance(replay["counts_json"], str)
    assert PHONE not in replay["counts_json"]
    assert "[PHONE]" in replay["counts_json"]
    case = json.loads(
        (destination / "evaluation_case_results.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()[0]
    )
    assert case["expected_json"] == ["ok", {"email": "[EMAIL]"}, 7, None]
    assert case["predicted_json"] is None
    assert PHONE not in _all_text(destination)
    assert EMAIL not in _all_text(destination)
    assert ROLL not in _all_text(destination)


def test_masked_export_contains_no_personal_text_or_credentials(
    tmp_path: Path,
) -> None:
    database = _database(tmp_path)
    destination = tmp_path / "export-masked"

    export_database(database, destination=destination, masked=True, exported_at=NOW)
    text = _all_text(destination)

    for raw in (PHONE, EMAIL, ROLL, "SECRET-TOKEN-HASH", "SECRET-CODE-HASH",
                "SECRET-SALT", "SECRET-IDEMPOTENCY-KEY", "SECRET-RESPONSE-BODY",
                SECRET_HASH, "SECRET-PUSH-TOKEN"):
        assert raw not in text
    assert PHONE_PLACEHOLDER in text
    assert EMAIL_PLACEHOLDER in text
    assert ROLL_NO_PLACEHOLDER in text


def test_an_unmasked_export_keeps_text_but_still_excludes_credentials(
    tmp_path: Path,
) -> None:
    database = _database(tmp_path)
    destination = tmp_path / "export-raw"

    export_database(database, destination=destination, masked=False, exported_at=NOW)
    text = _all_text(destination)

    assert PHONE in text
    assert EMAIL in text
    assert "SECRET-TOKEN-HASH" not in text
    assert "SECRET-CODE-HASH" not in text
    assert "SECRET-IDEMPOTENCY-KEY" not in text
    assert "SECRET-PUSH-TOKEN" not in text
    # The roll-number *column* is the login credential; it is never selected.
    assert '"roll_number"' not in text
    assert "R-ADMIN" not in text


def test_export_refuses_to_overwrite_a_non_empty_destination(
    tmp_path: Path,
) -> None:
    database = _database(tmp_path)
    destination = tmp_path / "occupied"
    destination.mkdir()
    (destination / "keep.txt").write_text("operator file", encoding="utf-8")

    with pytest.raises(ExportError):
        export_database(database, destination=destination, masked=True, exported_at=NOW)
    assert (destination / "keep.txt").read_text(encoding="utf-8") == "operator file"


def test_export_refuses_a_destination_inside_the_repository(
    tmp_path: Path,
) -> None:
    """A destination under the repo would mix operator data into source control."""
    database = _database(tmp_path)
    destination = REPO_ROOT / "export-must-not-be-created"
    assert not destination.exists()
    try:
        with pytest.raises(ExportError, match="repository"):
            export_database(
                database, destination=destination, masked=True, exported_at=NOW
            )
        assert not destination.exists()
    finally:
        shutil.rmtree(destination, ignore_errors=True)


def test_export_refuses_an_existing_manifest_before_any_other_check(
    tmp_path: Path,
) -> None:
    """An existing export is never overwritten; the refusal names the manifest."""
    database = _database(tmp_path)
    destination = tmp_path / "existing-export"
    destination.mkdir()
    manifest = destination / "manifest.json"
    manifest.write_text('{"keep": true}', encoding="utf-8")

    with pytest.raises(ExportError, match="manifest"):
        export_database(
            database, destination=destination, masked=True, exported_at=NOW
        )

    assert manifest.read_text(encoding="utf-8") == '{"keep": true}'
    assert sorted(path.name for path in destination.iterdir()) == ["manifest.json"]


def test_export_does_not_write_to_the_source_database(tmp_path: Path) -> None:
    database = _database(tmp_path)
    before = database.stat().st_mtime_ns
    connection = connect(database)
    try:
        counts_before = {
            table: connection.execute(
                f"SELECT COUNT(*) AS n FROM {table}"
            ).fetchone()["n"]
            for table in ("person", "system_control", "authorization_denial")
        }
    finally:
        connection.close()

    export_database(
        database, destination=tmp_path / "read-only", masked=True, exported_at=NOW
    )

    connection = connect(database)
    try:
        counts_after = {
            table: connection.execute(
                f"SELECT COUNT(*) AS n FROM {table}"
            ).fetchone()["n"]
            for table in ("person", "system_control", "authorization_denial")
        }
    finally:
        connection.close()
    assert counts_after == counts_before
    assert database.stat().st_mtime_ns == before


def test_the_export_cli_writes_files_and_prints_counts_only(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    database = _database(tmp_path)
    destination = tmp_path / "cli-export"

    code = main(
        [
            "export",
            "--db",
            str(database),
            "--destination",
            str(destination),
        ]
    )

    assert code == 0
    out = capsys.readouterr().out
    assert (destination / "manifest.json").exists()
    assert PHONE not in out
    assert EMAIL not in out
    assert "SECRET-TOKEN-HASH" not in out
    assert "SECRET-PUSH-TOKEN" not in out
    assert "masked=True" in out


def test_the_export_cli_refuses_unmasked_without_the_acknowledgement(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    database = _database(tmp_path)
    destination = tmp_path / "cli-unmasked-refused"

    code = main(
        [
            "export",
            "--db",
            str(database),
            "--destination",
            str(destination),
            "--unmasked",
        ]
    )

    assert code == 2
    assert not destination.exists()
    err = capsys.readouterr().err
    assert "--i-understand-this-contains-real-data" in err


def test_the_export_cli_accepts_unmasked_with_one_acknowledgement_warning(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    database = _database(tmp_path)
    destination = tmp_path / "cli-unmasked"

    code = main(
        [
            "export",
            "--db",
            str(database),
            "--destination",
            str(destination),
            "--unmasked",
            "--i-understand-this-contains-real-data",
        ]
    )

    assert code == 0
    assert json.loads(
        (destination / "manifest.json").read_text(encoding="utf-8")
    )["masked"] is False
    assert PHONE in _all_text(destination)
    captured = capsys.readouterr()
    warnings = [line for line in captured.err.splitlines() if line.strip()]
    assert len(warnings) == 1
    assert "unmasked" in warnings[0].lower()
    assert PHONE not in captured.err
    assert EMAIL not in captured.err
    assert "SECRET-TOKEN-HASH" not in captured.out + captured.err


@pytest.mark.parametrize(
    "args",
    [
        ["export"],
        ["export", "--db", "x.db"],
        ["export", "--destination", "out"],
        ["export", "--db", "x.db", "--destination", "out", "--unknown"],
    ],
)
def test_the_export_cli_rejects_incomplete_or_unknown_arguments(
    args: list[str],
) -> None:
    assert main(args) == 2
