"""Run the test suite in N chunks and print one summary line per chunk.

Usage::

    python scripts/run_tests_chunked.py <chunk 1..N> [N]

The full pytest output is written to a temporary file; only the summary line is
printed so a long run stays readable. The chunk count defaults to 10.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"


def _chunks(total: int) -> list[list[Path]]:
    files = sorted(TESTS.glob("test_*.py"))
    if not files:
        raise SystemExit("no test files found")
    size = max(1, (len(files) + total - 1) // total)
    return [files[index : index + size] for index in range(0, len(files), size)]


def main(argv: list[str]) -> int:
    if not argv:
        raise SystemExit("usage: run_tests_chunked.py <chunk> [total]")
    index = int(argv[0])
    total = int(argv[1]) if len(argv) > 1 else 10
    groups = _chunks(total)
    if not 1 <= index <= len(groups):
        raise SystemExit(f"chunk must be 1..{len(groups)}")
    selected = [str(path.relative_to(ROOT)) for path in groups[index - 1]]
    # The project's addopts already pass ``-q``; a second ``-q`` would also
    # suppress the final "N passed" line this script reports.
    command = [sys.executable, "-m", "pytest", *selected]
    with tempfile.TemporaryDirectory() as temporary:
        log = Path(temporary) / "pytest.log"
        with log.open("w", encoding="utf-8", errors="replace") as handle:
            completed = subprocess.run(
                command, cwd=ROOT, stdout=handle, stderr=subprocess.STDOUT
            )
        lines = [
            line.strip()
            for line in log.read_text(encoding="utf-8", errors="replace").splitlines()
            if line.strip()
        ]
    summary = lines[-1] if lines else "no output"
    print(f"chunk {index}/{total}: {summary}")
    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
