"""Run a stable partition of pytest tests and print concise results."""

from __future__ import annotations

import contextlib
import io
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FAILURES = ROOT / ".pytest-chunk-failures"
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
if not PYTHON.exists():
    PYTHON = Path(sys.executable)

if PYTHON.resolve() != Path(sys.executable).resolve():
    raise SystemExit(subprocess.call([str(PYTHON), str(Path(__file__).resolve()), *sys.argv[1:]]))
SUMMARY = re.compile(r"(?m)^=+ .* in [^\n]+ =+$")
FAILED = re.compile(r"(?m)^(?:FAILED|ERROR) (.+)$")


def pytest(*args: str) -> subprocess.CompletedProcess[str]:
    # pytest accepts arbitrary-length argument lists in-process; Windows limits
    # subprocess command lines and the full node ID list can exceed that limit.
    if args and args[0] != "--collect-only":
        import pytest as pytest_module

        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = pytest_module.main(["-p", "no:cacheprovider", "-o", "addopts=", *args])
        return subprocess.CompletedProcess(args, int(code), output.getvalue())
    return subprocess.run(
        [str(PYTHON), "-m", "pytest", "-p", "no:cacheprovider", "-o", "addopts=", *args],
        cwd=ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )


def collected(skip_demo: bool) -> list[str]:
    result = pytest("--collect-only", "-q")
    if result.returncode:
        print("collection failed")
        for line in result.stdout.splitlines():
            if line.startswith(("ERROR", "ImportError", "ModuleNotFoundError")):
                print(line)
        raise SystemExit(result.returncode)
    ids = [line.strip() for line in result.stdout.splitlines() if "::" in line]
    return [node for node in ids if not skip_demo or "test_demo_pipeline.py" not in node]


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: run_tests_chunked.py N 5 [--skip-demo] | failed [--skip-demo]")
        return 2
    skip_demo = "--skip-demo" in sys.argv[1:]
    if sys.argv[1] == "failed":
        if not FAILURES.exists():
            print("failed tests: none recorded")
            return 0
        nodes = FAILURES.read_text(encoding="utf-8").splitlines()
    else:
        if len(sys.argv) < 3:
            print("chunk count required")
            return 2
        chunk, count = int(sys.argv[1]), int(sys.argv[2])
        if count < 1 or chunk < 1 or chunk > count:
            print("chunk must be between 1 and count")
            return 2
        nodes = [n for i, n in enumerate(collected(skip_demo)) if i % count == chunk - 1]
    if not nodes:
        print("no tests selected")
        return 0
    result = pytest(*nodes)
    summaries = SUMMARY.findall(result.stdout)
    summary = (
        summaries[-1].strip("= ")
        if summaries
        else f"pytest exited {result.returncode} without a summary"
    )
    print(summary)
    failures = FAILED.findall(result.stdout)
    if result.returncode:
        print("failing tests:")
        print("\n".join(failures) if failures else "(no node IDs reported)")
        FAILURES.write_text("\n".join(failures) + ("\n" if failures else ""), encoding="utf-8")
    elif sys.argv[1] == "failed":
        FAILURES.unlink(missing_ok=True)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
