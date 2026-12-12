# FC/FCO Progress
PLAN_APPROVED: no
Branch: feat/fc-fco
Status: PLAN WRITTEN — AWAITING HUMAN APPROVAL
## Commands
- test: `.venv\Scripts\python.exe -m pytest -q` at end of every backend slice | lint: `.venv\Scripts\ruff.exe check .` | typecheck: `.venv\Scripts\mypy.exe` (app commands in PLAN.md)
## Slices
- [ ] S1a role model, default-deny allowlist, task ineligibility — plan amended
- [ ] S1b overview and Heads directory reads — plan amended
- [ ] S2a FCO approval authority — plan amended
- [ ] S2b tracking read model and in-app nudges — plan amended
- [ ] S2c FC festival-task assignment — plan amended
- [ ] S3 announcement audience, feed, sent view and fan-out — plan amended
- [ ] S4a escalation record, eligibility and read APIs — plan amended
- [ ] S4b escalation lifecycle and notifications — plan amended; last backend slice
- [ ] S5a role foundation/API contracts — after backend
- [ ] S5b overview, directory, announcements and FC task assignment UI — after backend
- [ ] S5c FCO coordination, approval and escalation UI — after backend
## Current slice
Await human approval of the amended plan. `PLAN_APPROVED` remains `no`; no implementation slice is authorized.
## In-flight
About to amend `PLAN.md` and `PROGRESS.md` for SPEC §§4.6 and 5.8; next verify only those two files changed. No feature code or tests.
## Decisions
- `docs/fcfco/SPEC.md` is authoritative; preserve applicable SRS workflows.
- Preserve direct Head cross-vertical go-live (FR-XV-02); FCO is an additional decider only for pending AH cross-vertical requests, retaining target Head/AH recipients and first-decision-wins.
- FC/FCO may have zero vertical memberships and must have no `reports_to`; default-deny all routes outside the named allowlist. FC can never be an assignee. FCO is assignable only through FC festival-task assignment, never via vertical-task paths.
- Escalation eligibility is pending cross-vertical requests and live, not-completed cross-vertical tasks only.
- “Remind” means an explicit in-app nudge; no scheduled reminders.
- “All verticals” announcement audience snapshots vertical IDs at publication.
- Festival-level FC assignments use separate task/history storage because existing task rows require vertical IDs and encode vertical workflow invariants.
## Deviations / open questions for the human
- No approval granted. Dependency/delay reporting is limited by the existing absence of explicit dependency edges and due dates, as recorded in PLAN.md Known limitations.
## Known limitations
- Audit was source inspection only. No tests were run during this planning phase.
