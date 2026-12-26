"""Festival-task service concurrency (S2c; NFR-CON-02, FR-TSK-11)."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

from backend.db.connection import connect
from backend.festival_tasks import (
    FestivalTaskStateError,
    cancel_festival_task,
    create_festival_task,
    update_festival_task_status,
)
from tests.api_fixtures import build_harness, seed_world

FC_ID = 20
FC2_ID = 21
FCO_ID = 22
HEAD2_ID = 8

FC_ROLL = "R-FC"
HEAD2_ROLL = "R-HEAD2"

RACE_AT = "2026-11-13T09:05:00+00:00"


def _global_person(
    database: Path, person_id: int, role: str, roll: str, name: str
) -> None:
    connection = connect(database)
    try:
        connection.execute(
            "INSERT INTO person (id, name, discord_user_id, phone, role,"
            " active, roll_number) VALUES (?, ?, ?, ?, ?, 1, ?)",
            (
                person_id,
                name,
                f"user-{person_id}",
                f"synthetic-phone-{person_id}",
                role,
                roll,
            ),
        )
        connection.commit()
    finally:
        connection.close()


def _seed(database: Path) -> None:
    seed_world(database)
    _global_person(database, FC_ID, "FC", FC_ROLL, "Festival Chief")
    _global_person(database, FC2_ID, "FC", "R-FC2", "Second Chief")
    _global_person(database, FCO_ID, "FCO", "R-FCO", "Festival Coordinator")
    connection = connect(database)
    try:
        connection.execute(
            "INSERT INTO person (id, name, discord_user_id, phone, role,"
            " active, roll_number) VALUES (?, 'Head Two',"
            " '100000000000000008', 'synthetic-phone-8', 'Head', 1, ?)",
            (HEAD2_ID, HEAD2_ROLL),
        )
        connection.execute(
            "INSERT INTO person_vertical (person_id, vertical_id) VALUES (?, 2)",
            (HEAD2_ID,),
        )
        connection.commit()
    finally:
        connection.close()


def _rows(database: Path, sql: str, parameters: tuple[object, ...] = ()):
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    try:
        return connection.execute(sql, parameters).fetchall()
    finally:
        connection.close()


def test_completion_races_cancellation_with_one_winner(tmp_path: Path) -> None:
    harness = build_harness(tmp_path, database_name="festival-race.db")
    _seed(harness.database)

    connection = connect(harness.database)
    try:
        task_id = create_festival_task(
            connection,
            actor_person_id=FC_ID,
            assignee_person_id=HEAD2_ID,
            description="Race the closing gate",
            now="2026-11-13T09:00:00+00:00",
        ).id
        update_festival_task_status(
            connection,
            task_id,
            actor_person_id=HEAD2_ID,
            status="IN_PROGRESS",
            now="2026-11-13T09:01:00+00:00",
        )
    finally:
        connection.close()

    barrier = threading.Barrier(2)
    outcomes: list[str] = []
    lock = threading.Lock()

    def worker(kind: str) -> None:
        worker_connection = connect(harness.database)
        try:
            barrier.wait()
            if kind == "complete":
                update_festival_task_status(
                    worker_connection,
                    task_id,
                    actor_person_id=HEAD2_ID,
                    status="COMPLETED",
                    now=RACE_AT,
                )
            else:
                cancel_festival_task(
                    worker_connection,
                    task_id,
                    actor_person_id=FC_ID,
                    reason="Venue closed",
                    now=RACE_AT,
                )
        except FestivalTaskStateError:
            with lock:
                outcomes.append(f"{kind}:refused")
        else:
            with lock:
                outcomes.append(f"{kind}:won")
        finally:
            worker_connection.close()

    threads = [
        threading.Thread(target=worker, args=("complete",)),
        threading.Thread(target=worker, args=("cancel",)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(outcomes) in (
        ["cancel:refused", "complete:won"],
        ["cancel:won", "complete:refused"],
    )

    task = _rows(
        harness.database,
        "SELECT CASE WHEN t.cancellation = 'CANCELLED' THEN t.cancellation"
        " ELSE a.work_status END AS status,"
        " (SELECT reason FROM task_history WHERE task_id = t.id"
        " AND field_name = 'cancellation') AS cancellation_reason"
        " FROM task AS t JOIN task_assignee AS a ON a.task_id = t.id WHERE t.id = ?",
        (task_id,),
    )[0]
    history = _rows(
        harness.database,
        "SELECT field_name, old_value, new_value FROM task_history"
        " WHERE task_id = ? ORDER BY id",
        (task_id,),
    )
    notifications = _rows(
        harness.database,
        "SELECT event_type, recipient_person_id FROM notification"
        " WHERE task_id = ? ORDER BY id",
        (task_id,),
    )
    assert len(history) == 4
    assert len(notifications) == 4
    if task["status"] == "COMPLETED":
        assert (history[-1]["old_value"], history[-1]["new_value"]) == (
            "IN_PROGRESS",
            "COMPLETED",
        )
        assert notifications[-1]["recipient_person_id"] == FC_ID
    else:
        assert task["status"] == "CANCELLED"
        assert task["cancellation_reason"] == "Venue closed"
        assert (history[-1]["old_value"], history[-1]["new_value"]) == (
            "ACTIVE",
            "CANCELLED",
        )
        assert notifications[-1]["recipient_person_id"] == HEAD2_ID
