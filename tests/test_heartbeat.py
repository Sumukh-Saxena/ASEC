"""S9 heartbeat files are private metadata with atomic replacement."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from backend.heartbeat import get_heartbeat_path, read_heartbeat, write_heartbeat

NOW = "2026-12-11T12:00:00+00:00"


def test_heartbeat_round_trips_utc_timestamp_and_actual_interval(tmp_path: Path) -> None:
    database = tmp_path / "asec.db"

    write_heartbeat(database, process="worker", timestamp=NOW, interval_seconds=7.5)

    heartbeat = read_heartbeat(database, process="worker")
    assert heartbeat.timestamp == NOW
    assert heartbeat.interval_seconds == 7.5
    assert get_heartbeat_path(database, process="worker").name == "asec.db.worker.heartbeat"


def test_concurrent_writes_leave_one_complete_heartbeat_and_no_temp_files(
    tmp_path: Path,
) -> None:
    database = tmp_path / "asec.db"

    def write(index: int) -> None:
        write_heartbeat(
            database,
            process="deliver",
            timestamp=NOW,
            interval_seconds=float(index + 1),
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(write, range(32)))

    result = read_heartbeat(database, process="deliver")
    assert result.timestamp == NOW
    assert 1 <= result.interval_seconds <= 32
    assert sorted(path.name for path in tmp_path.iterdir()) == [
        "asec.db.deliver.heartbeat"
    ]


@pytest.mark.parametrize(
    "payload",
    [
        "",
        "not-json",
        '{"timestamp":"bad"}',
        '{"timestamp":"2026-12-11T12:00:00Z","interval_seconds":0}',
    ],
)
def test_malformed_heartbeat_is_rejected(tmp_path: Path, payload: str) -> None:
    database = tmp_path / "asec.db"
    path = get_heartbeat_path(database, process="worker")
    path.write_text(payload, encoding="utf-8")

    with pytest.raises(ValueError):
        read_heartbeat(database, process="worker")
