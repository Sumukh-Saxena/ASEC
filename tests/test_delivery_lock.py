"""The single-process delivery lock (FR-NOT-04, NFR-REL-01).

The lock is an OS advisory lock on an empty file beside the database. It is
released when the process exits, including Ctrl+C, so a restart can proceed.
A second delivery process must refuse rather than resend in-flight rows.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from backend.delivery_lock import (
    DeliveryAlreadyRunning,
    delivery_lock,
    lock_path,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_lock_path_is_beside_the_database(tmp_path: Path) -> None:
    database = tmp_path / "demo.db"

    path = lock_path(database)

    assert path.parent == database.parent.resolve()
    assert path.name == "demo.db.deliver.lock"


def test_lock_file_is_empty(tmp_path: Path) -> None:
    database = tmp_path / "demo.db"

    with delivery_lock(database) as path:
        assert path.exists()
        assert path.read_bytes() == b""


def test_lock_is_exclusive_across_processes(tmp_path: Path) -> None:
    database = tmp_path / "demo.db"
    script = (
        "import sys\n"
        "from backend.delivery_lock import DeliveryAlreadyRunning, delivery_lock\n"
        "try:\n"
        "    with delivery_lock(sys.argv[1]):\n"
        "        print('ACQUIRED')\n"
        "except DeliveryAlreadyRunning:\n"
        "    print('BUSY')\n"
    )

    with delivery_lock(database):
        result = subprocess.run(
            [sys.executable, "-c", script, str(database)],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "BUSY"


def test_second_lock_in_the_same_process_is_refused(tmp_path: Path) -> None:
    database = tmp_path / "demo.db"

    with delivery_lock(database):
        with pytest.raises(DeliveryAlreadyRunning):
            with delivery_lock(database):
                pass


def test_lock_is_released_when_the_context_exits(tmp_path: Path) -> None:
    database = tmp_path / "demo.db"

    with delivery_lock(database):
        pass
    with delivery_lock(database):
        pass
