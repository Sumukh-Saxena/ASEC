# FC/FCO Implementation Plan

Status: proposal only; implementation requires `PLAN_APPROVED: yes` set by the human in `PROGRESS.md`.
Source: `docs/fcfco/SPEC.md` (feature scope); preserve applicable `docs/SRS.md` requirements listed in `AUDIT.md`. No new SRS IDs are proposed.

## Integration choices

- Keep the existing Admin → Heads → AHs → Volunteers structure, multi-vertical membership, and all current role authority.
- Keep FR-XV-02: a Head's cross-vertical task is live when accepted. For an AH's pending cross-vertical request (FR-XV-03), FCOs become additional org-wide eligible readers/deciders; existing target Head/AH recipients remain eligible. The existing atomic first-decision-wins rule continues to settle races, so no duplicate approval stage is introduced and no existing Head/AH responsibility is removed.
- FCO approval does not apply to ordinary same-vertical tasks. FC receives no approval, escalation, task-management or Admin capability. No FCO→FC path.
- Add formal escalation as task-linked records and a separate lifecycle, not a task-state or approval-state mutation. Escalation actions remain restricted to involved Heads/AHs and FCO handlers.
- Add direct FC/FCO announcement publication with one/multiple/all vertical audiences; reuse notification staging, per-recipient fan-out and existing delivery preferences.

## Ordered slices

Each slice is independently testable and committed. Backend slices come first; escalation is the final backend slice. Frontend screens follow their backend APIs in S5. Every slice adds a positive and a negative server permission test plus the slice-specific regression cases below.

### S1 — Backend roles, authorization, and org read models

**Feature scope:** SPEC §§4.2–4.3, 5.2 (read-only overview/directory); §8. **SRS:** FR-ROS-01/02, FR-AUT-01/04/05, NFR-SEC-03.

**Files:**
- Modify `backend/db/migrations/0031_fcfco_roles.sql` (new): SQLite-safe rebuild to widen `person.role` CHECK to FC/FCO, preserving all rows, reporting lines, indexes/constraints and foreign keys.
- Modify `backend/api/matrix.py`, `backend/roster.py`, `backend/visibility.py`, `backend/api/handlers.py`, `backend/api/read_models.py`, `backend/api/serializers.py`, `backend/dashboards.py` only as needed for role recognition, server permissions, explicit all-vertical Head contacts and high-level (non-task-detail) status/Head overview.
- Add `tests/test_migrations_fcfco_roles.py`, `tests/test_api_fcfco_directory.py`; extend `tests/test_api_authorization_matrix.py`, `tests/test_roster.py`, `tests/test_api_verticals.py`.

**DB/API:** migration only widens role values; preserve membership model. Add authenticated FC/FCO read endpoint(s) for high-level overview and Heads directory/contact numbers. FCO can see coordination-relevant contacts; detailed tasks/volunteer activity are excluded from FC surfaces.

**Tests:** FC/FCO positive read access; Volunteer/AH negative access where prohibited; assert FC/FCO denial on detailed tasks, approval, escalation, membership/admin routes; existing four roles and membership remain unchanged; migration up/down-data preservation and foreign-key checks.

### S2 — Backend FCO approval authority

**Feature scope:** SPEC §§5.2, 5.4, 5.7, 10. **SRS:** FR-XV-02..06, FR-AUT-01/02/06, FR-NOT-01/04/05.

**Files:** modify `backend/api/matrix.py`, `backend/api/handlers.py`, `backend/approvals.py`, `backend/notification_events.py`, `backend/notification_delivery.py`; add/adjust `tests/test_api_fcfco_approvals.py`, `tests/test_approval_service.py`, `tests/test_api_approvals.py`, `tests/test_api_authorization_matrix.py`, `tests/test_notification_events.py`.

**DB/API:** no new table expected: FCO eligibility is org-wide for pending AH cross-vertical requests. Extend list/read/decision authorization on the existing routes; keep atomic decision, actor/time history, dedupe and first-decision-wins. Notify requester and the appropriate existing audience on FCO decisions through current staged events. Ensure cross-vertical-only check at service boundary.

**Tests:** FCO can list/read/approve/reject pending cross-vertical requests; FCO denied same-vertical approval and task management; FC/Volunteer denied; target Heads/AHs still decide; concurrent/late decisions keep first-decision-wins; Head-authored direct task remains live; existing notifications and Admin override remain intact.

### S3 — Backend targeted announcements and notifications

**Feature scope:** SPEC §§4.4, 5.6, 10. **SRS:** FR-NOT-01/04/05/06, FR-AUT-01/02, NFR-CON-02.

**Files:** add `backend/db/migrations/0032_fcfco_announcements.sql` if storage must represent sender plus a many-vertical audience; modify `backend/api/matrix.py`, `backend/api/handlers.py`, `backend/review.py` only if shared announcement construction is needed, `backend/notification_events.py`, `backend/notification_delivery.py`, and add an announcement publishing service/API module if needed. Add `tests/test_api_fcfco_announcements.py`, `tests/test_fcfco_announcement_fanout.py`, migration coverage; extend `tests/test_announcement_fanout.py`.

**DB/API:** direct authenticated publication for FC/FCO; one or more vertical IDs or all-vertical audience; persist sender, content, audience and publication time. Existing proposal-based Head/AH announcements retain their behavior. Fan out once per active recipient, deduplicated by existing event infrastructure; respect delivery preferences/retries.

**Tests:** FC/FCO one/multi/all audiences; unauthorized roles denied; Head/AH current audience rules unchanged; reject invalid/empty audiences; dedupe recipients belonging to multiple targeted verticals; delivery retry does not duplicate notifications.

### S4 — Backend formal FCO escalation (last backend slice)

**Feature scope:** SPEC §§5.5, 5.7, 10. **SRS:** FR-XV-03..06, FR-TSK-11, FR-AUT-01/02/06, FR-NOT-01/04/05.

**Files:** add `backend/db/migrations/0033_fcfco_escalations.sql` and focused escalation service module; modify `backend/api/matrix.py`, `backend/api/handlers.py`, `backend/notification_events.py`, `backend/notification_delivery.py`; add `tests/test_fcfco_escalation_service.py`, `tests/test_api_fcfco_escalations.py`, migration and notification tests.

**DB/API:** task-linked escalation with reason, raiser, created/updated timestamps, neutral status, optional handling FCO and append-only action/history. Add escalate, FCO inbox/read, and authorized status update endpoints. Notify FCOs on escalation and relevant users on meaningful status updates. No endpoint or role path escalates to FC.

**Tests:** involved Head/AH can escalate; unrelated roles/users cannot; FCO receives and handles; raiser can view status; task and approval state remain independent; FC cannot read/handle; status/action actor/time recorded; retry-safe notifications and authorization denials.

### S5 — Frontend FC/FCO surfaces

**Feature scope:** SPEC §§9–10. **SRS:** FR-UI-02..08 and backend contracts from S1–S4.

**Files:** modify `app/src/roles/roleConfig.ts`, `app/src/navigation/RootNavigator.tsx`, `app/src/api/contract.ts`, `app/src/api/validators.ts`, `app/src/dashboard/dashboardApi.ts`; add role-appropriate overview, Heads directory, announcement, FCO coordination/approvals/escalation screens and API clients under `app/src/`; extend relevant `app/__tests__/screens/*`, `app/__tests__/api/*`, navigation tests.

**UI:** FC gets high-level overview, Heads/contact directory, selected-vertical announcement flow. FCO additionally gets cross-vertical requests, pending approvals, escalation inbox/status and relevant coordination contacts. Do not register internal task or Admin screens for FC; FCO approval actions remain scoped to cross-vertical requests.

**Tests:** screen/navigation visibility by role; API contract validation; FC/FCO actions visible and usable for authorized role; FC/FCO restricted actions absent; existing Admin/Head/AH/Volunteer navigation and screens regressions pass. Backend remains the authority regardless of UI.

## Checks and commands

- Backend slice checks: `.venv\Scripts\python.exe -m pytest <focused tests> -q`; then `.venv\Scripts\python.exe -m pytest -q` when agreed for the slice; `.venv\Scripts\ruff.exe check .`; `.venv\Scripts\mypy.exe`; OpenAPI freshness via the repository's `backend openapi --check` command (confirm executable form from CLI before use).
- App checks for S5: prepend the existing fnm Node 24.16.0 installation directory to PATH; from `app`: `npm test -- --runInBand`, `npm run lint`, `npm run typecheck`.
- No check was run during audit/planning. Each implementation slice will record exact commands and observed outcomes in `PROGRESS.md`.

## Regression risks and controls

- Role CHECK rebuild may lose FK/index/trigger details: migration tests must inspect preserved constraints, memberships and data.
- Authorization matrix is exhaustive: update role order/cells/routes/tests together and keep service-level checks authoritative.
- Directory expands access to contact data: add a narrowly scoped FC/FCO exception and avoid task/message/volunteer payloads.
- FCO approval could disrupt Head/AH authority: add a separate eligibility path only for pending AH cross-vertical requests; retain old recipients, direct Head go-live, atomic first-decision-wins, and existing notifications.
- Multi-vertical announcement fan-out risks duplicates or audience leakage: validate target IDs server-side and deduplicate active recipient IDs before staging.
- Escalation must not alter task lifecycle/approval fields and must not expose unrelated task or personal data.
- Admin functions, roster assignments, and existing roles remain unchanged; tests cover each.

## Open questions

None blocking the plan. The human plan approval must approve the integration choices above; implementation will stop if source inspection or tests show these choices conflict with the SPEC or SRS.
