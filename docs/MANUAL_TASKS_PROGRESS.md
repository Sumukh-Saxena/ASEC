# Manual tasks + reporting line progress

Baseline for this work: commit `f0d4932`, clean tree. No commit is made by this
slice; every line below records a command that was actually run.

## Checkpoint A: manual task creation

Run 2026-12-05 on the working tree described by `docs/MANUAL_TASKS.md`.

| Command | Actual result |
|---|---|
| `.venv\Scripts\python.exe -m pytest -q` | exit 0 (2159 tests collected; project `addopts = "-q"` suppresses the summary line) |
| `.venv\Scripts\python.exe -m ruff check backend tests` | `All checks passed!` (exit 0) |
| `.venv\Scripts\python.exe -m mypy backend` | `Success: no issues found in 47 source files` (exit 0) |
| `.venv\Scripts\python.exe -m backend openapi --check` | `openapi: up to date` (exit 0) |
| `git status --short` | expected slice files only; no commit or staged change |

New test files: `tests/test_manual_tasks.py` (27 passed) and
`tests/test_api_manual_tasks.py` (22 passed). Existing tests were changed only
for the new migration (`1..28`) and the exact route table (`/tasks` now has
`GET` and `POST`); the full suite above is green.

## Checkpoint B: direct-manager visibility

Run 2026-12-05 on the working tree described by `docs/REPORTING_LINE.md`.
RED evidence before implementation: `13 failed, 58 passed` across
`tests/test_api_manager.py`, `tests/test_api_visibility.py` and
`tests/test_api_routes.py`; the focused post-implementation run was
`170 passed in 133.17s`.

| Command | Actual result |
|---|---|
| `.venv\Scripts\python.exe -m pytest -o addopts="" -q` | `2172 passed in 548.98s (0:09:08)`, exit 0 |
| `.venv\Scripts\python.exe -m ruff check backend tests` | `All checks passed!` (exit 0) |
| `.venv\Scripts\python.exe -m mypy backend` | `Success: no issues found in 47 source files` (exit 0) |
| `.venv\Scripts\python.exe -m backend openapi --check` | `openapi: up to date` (exit 0) |
| `git diff --check` | silent (exit 0) |
| `git status --short` | expected slice files only; nothing staged or committed |

The new tests cover the direct-manager edge (immediate only), the active-only
rule, the `null` response, role-agnostic access, the exact payload keys, and
NFR-SEC-03 exception (d) without changing `can_view_person`.

CHECKPOINT MANUAL TASKS + REPORTING LINE GREEN - safe to commit
