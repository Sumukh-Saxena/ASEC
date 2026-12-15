"""D3: unknown/unsupported senders stay visible and never become proposals.

The live path has no FC/FCO role (FR-PM-09): an author whose Discord id is not
on the roster, including one who would have been an FC or FCO, is stored as an
unknown sender. The message is preserved as evidence, flagged
``flag_unknown_sender``, counted on the Admin dashboard, and it can never make
its bucket proposal-pending because proposal eligibility needs a known, active
AH/Head roster person (FR-PRP-02).

Everything here goes through the real :func:`backend.ingest.ingest_message`
path. No network, no model call.
"""

from __future__ import annotations

import sqlite3

import pytest

from backend import dashboards
from backend.db.connection import connect
from backend.db.migrations import apply_migrations
from backend.ingest import MessageEvent, ingest_message
from backend.proposals import proposal_pending_buckets

#: An id that is not on the roster: the FC/FCO case without an FC role.
UNKNOWN_DISCORD_ID = "700000000000000001"
AH_DISCORD_ID = "700000000000000002"

NOW = "2026-12-15T09:00:00+00:00"
GROUP_AT = "2026-12-15T08:58:00+00:00"


@pytest.fixture()
def conn() -> sqlite3.Connection:
    connection = connect(":memory:")
    apply_migrations(connection)
    connection.execute("INSERT INTO vertical (id, name) VALUES (1, 'Events')")
    connection.execute(
        "INSERT INTO source_group (id, discord_channel_id, vertical_id)"
        " VALUES (1, 'chan-1', 1)"
    )
    connection.execute(
        "INSERT INTO person (id, name, discord_user_id, phone, role, active,"
        " roll_number) VALUES (3, 'AH Person', ?, 'phone-synthetic-1', 'AH', 1,"
        " 'R-AH')",
        (AH_DISCORD_ID,),
    )
    connection.execute(
        "INSERT INTO person_vertical (person_id, vertical_id) VALUES (3, 1)"
    )
    connection.commit()
    return connection


def _event(
    key: str,
    sender_discord_user_id: str | None,
    *,
    received_at: str = GROUP_AT,
) -> MessageEvent:
    return MessageEvent(
        source="discord",
        source_message_id=key,
        discord_channel_id="chan-1",
        sender_discord_user_id=sender_discord_user_id,
        event_timestamp=received_at,
        received_at=received_at,
        content="stage 4 needs two more volunteers",
    )


def _message_row(conn: sqlite3.Connection, message_id: int) -> sqlite3.Row:
    return conn.execute(
        "SELECT sender_person_id, flag_unknown_sender, content"
        " FROM source_message WHERE id = ?",
        (message_id,),
    ).fetchone()


def _proposal_ready_bucket(
    conn: sqlite3.Connection, *, message_id: int, bucket_id: int
) -> None:
    """One PROCESSED bucket whose only RELEVANT message is ``message_id``."""
    conn.execute(
        "INSERT INTO bucket (id, group_id, start_event_timestamp,"
        " end_event_timestamp, processing_state)"
        " VALUES (?, 1, ?, ?, 'PROCESSED')",
        (bucket_id, GROUP_AT, GROUP_AT),
    )
    conn.execute(
        "INSERT INTO bucket_message (bucket_id, message_id, group_id)"
        " VALUES (?, ?, 1)",
        (bucket_id, message_id),
    )
    cursor = conn.execute(
        "INSERT INTO processing_attempt"
        " (stage, bucket_id, started_at, finished_at, outcome, model_id,"
        "  model_version, config_version)"
        " VALUES ('RELEVANCE_CLASSIFICATION', ?, ?, ?, 'SUCCEEDED',"
        "  'rel-model', 'v1', 'rel-prompt-1')",
        (bucket_id, GROUP_AT, GROUP_AT),
    )
    conn.execute(
        "INSERT INTO relevance_decision"
        " (bucket_id, message_id, attempt_id, decision, model_id,"
        "  model_version, prompt_version, decided_at)"
        " VALUES (?, ?, ?, 'RELEVANT', 'rel-model', 'v1', 'rel-prompt-1', ?)",
        (bucket_id, message_id, int(cursor.lastrowid or 0), GROUP_AT),
    )
    conn.commit()


def test_an_unrostered_author_is_stored_as_an_unknown_sender(
    conn: sqlite3.Connection,
) -> None:
    result = ingest_message(conn, _event("m-unknown", UNKNOWN_DISCORD_ID))

    row = _message_row(conn, result.message_id)
    assert result.created is True
    assert row["sender_person_id"] is None
    assert row["flag_unknown_sender"] == 1
    assert row["content"] == "stage 4 needs two more volunteers"


def test_a_known_roster_sender_is_resolved_and_not_flagged(
    conn: sqlite3.Connection,
) -> None:
    result = ingest_message(conn, _event("m-known", AH_DISCORD_ID))

    row = _message_row(conn, result.message_id)
    assert row["sender_person_id"] == 3
    assert row["flag_unknown_sender"] == 0


def test_the_admin_dashboard_counts_unknown_senders_in_the_window(
    conn: sqlite3.Connection,
) -> None:
    ingest_message(conn, _event("m-unknown-1", UNKNOWN_DISCORD_ID))
    ingest_message(conn, _event("m-unknown-2", "700000000000000009"))
    ingest_message(conn, _event("m-known", AH_DISCORD_ID))
    ingest_message(
        conn,
        _event("m-old", UNKNOWN_DISCORD_ID, received_at="2026-12-01T09:00:00+00:00"),
    )

    view = dashboards.admin_dashboard(conn, now=NOW)

    assert view.messages_total == 4
    assert view.messages_unknown_sender_last_24h == 2


def test_a_bucket_with_only_an_unknown_sender_is_never_proposal_pending(
    conn: sqlite3.Connection,
) -> None:
    result = ingest_message(conn, _event("m-unknown", UNKNOWN_DISCORD_ID))
    _proposal_ready_bucket(conn, message_id=result.message_id, bucket_id=1)

    assert proposal_pending_buckets(conn) == ()


def test_a_bucket_with_an_eligible_ah_sender_is_still_pending(
    conn: sqlite3.Connection,
) -> None:
    """Positive control: the pending query is live, not vacuous."""

    result = ingest_message(conn, _event("m-known", AH_DISCORD_ID))
    _proposal_ready_bucket(conn, message_id=result.message_id, bucket_id=2)

    assert proposal_pending_buckets(conn) == (2,)


def test_mixing_one_unknown_author_does_not_block_an_eligible_bucket(
    conn: sqlite3.Connection,
) -> None:
    known = ingest_message(conn, _event("m-known", AH_DISCORD_ID))
    unknown = ingest_message(conn, _event("m-unknown", UNKNOWN_DISCORD_ID))
    _proposal_ready_bucket(conn, message_id=known.message_id, bucket_id=3)
    conn.execute(
        "INSERT INTO bucket_message (bucket_id, message_id, group_id)"
        " VALUES (3, ?, 1)",
        (unknown.message_id,),
    )
    conn.commit()

    assert proposal_pending_buckets(conn) == (3,)
