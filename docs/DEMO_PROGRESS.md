# Demo Pipeline Progress

One line per checkpoint, in order. Commands were run with `.venv\Scripts\python.exe`.

- 2026-12-03 baseline: HEAD `0635a4b`, clean tree; `pytest` 2097 passed; `ruff check .` All checks passed; `mypy` Success: no issues found in 46 source files.
- 2026-12-03 RED: `pytest tests/test_demo_pipeline.py -q` failed collection with `ModuleNotFoundError: No module named 'backend.demo'` (the tests were written first).
- 2026-12-03 GREEN: `pytest tests/test_demo_pipeline.py -q` - 12 passed. Five-tick sequence (`tick-1` open, `tick-2` retryable failure, `tick-3`/`tick-4` assign+process, `tick-5` settles the last bucket); delivery snapshots now recorded between ticks.
- 2026-12-03 mutation 1 (remove the scripted classifier failure): `test_retry_evidence_and_failure_never_irrelevant` failed (`assert 0 == 1` at `first_settle.relevance_failed`); reverted, same test passed.
- 2026-12-03 mutation 2 (remove the unauthorized review attempt): `test_recorded_denial_from_the_unauthorized_attempt` failed (`assert 0 == 1`, no denial row); reverted, same test passed.
- 2026-12-03 mutation 3 (let the ambiguous "Rahul?" become an accepted assignment): `test_ambiguous_rahul_does_not_accept_or_assign` failed (`assert 1 == 0` at `rahul_proposals`); reverted, same test passed.
- 2026-12-03 mutation 4 (skip rejecting one proposal): `test_every_stage_has_the_expected_counts` failed (`assert 3 == 2` at `human-actions.proposals_pending`); reverted, same test passed.
- 2026-12-03 mutation 5 (put a phone-like number in the trace): `test_trace_never_prints_a_phone_number` failed (`assert <re.Match ... '+1 555 010 0002'> is None`); reverted, same test passed.
- 2026-12-03 final: `pytest` **2109 passed in 647.53s**; `ruff check .` **All checks passed**; `mypy` **Success: no issues found in 47 source files**.
- 2026-12-03 final: real `python -m backend demo-pipeline --db %TEMP%\asec-demo-checkpoint.db` produced all eleven stage lines (30 messages, 19 relevant / 11 irrelevant, 12 proposals, 8 tasks, 12 accepted assignments, 1 denial, 1 delivery failure then retry).
- 2026-12-03 final: `serve-api --dev-otp --port 8765` answered `GET /healthz` `{"status":"ok"}` and `GET /dashboard/admin` for `FAKE-ADMIN-01` with `messages.total=30`, `tasks.total=8`, `proposals.pending_review=2/accepted=9/rejected=1`, `notifications.delivered=46`; server stopped. `git status --short`: only `backend/__main__.py` modified plus the four new files.
