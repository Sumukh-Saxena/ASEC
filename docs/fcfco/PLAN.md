# FC/FCO Implementation Plan

Status: proposal only; implementation requires `PLAN_APPROVED: yes` set by the human in `PROGRESS.md`.
Source: `docs/fcfco/SPEC.md` (feature scope); preserve applicable `docs/SRS.md` requirements listed in `AUDIT.md`. No new SRS IDs are proposed.

## Integration choices

- Keep the existing Admin → Heads → AHs → Volunteers structure, multi-vertical membership, and current role authority. FC/FCO may have zero vertical memberships and must have no `reports_to` person.
- FC/FCO are organisation-wide roles but default-deny for every existing protected route unless explicitly named in the role-scoped allowlist. Common signed-in routes are `AUTH_LOGOUT`, `ME`, `ME_MANAGER`, `ME_CONSENT_READ`, `ME_CONSENT_ACCEPT`, `VERTICAL_LIST`, `NOTIFICATION_LIST`, `NOTIFICATION_READ`, `PUSH_ENDPOINT_REGISTER`, and `PUSH_ENDPOINT_DEACTIVATE`. Public health/readiness/sign-in endpoints remain public, not role grants. The only additional FC/FCO task routes are `POST /festival-tasks`, `GET /festival-tasks/assigned-by-me`, and `POST /festival-tasks/{task_id}/cancel` for FC (cancel only their own tasks), plus `GET /festival-tasks/assigned-to-me` and `POST /festival-tasks/{task_id}/status` for the assigned Head/FCO. The additional `GET /verticals/{vertical_id}/ah-contacts` lookup is FCO-only and accepts one vertical ID. Every other existing route remains denied, including all Admin, vertical task, team, assignment, and proposal routes. Domain services enforce the same boundaries. FC can never be a task assignee; FCO is assignable only through FC's festival-task path and is denied on every existing vertical task path.
- S1 step 0, before changing the role model: grep/audit all backend role enums, role CHECK constraints, OpenAPI schemas, TypeScript role unions, and notification event/subject CHECK constraints; record exact occurrences and add them to the S1a file list before implementation. Enumerate every planned event type: S2a reuses `CROSS_VERTICAL_DECISION`; S2b adds `FCO_COORDINATION_NUDGE`; S2c adds `FESTIVAL_TASK_ASSIGNED` and `FESTIVAL_TASK_STATUS_CHANGED` (cancellation reuses the latter); S3 reuses `ANNOUNCEMENT`; S4a adds `FCO_ESCALATION_RECEIVED`; S4b adds `FCO_ESCALATION_STATUS_CHANGED`. Do not assume the current audit's four-role findings are exhaustive.
- Keep FR-XV-02: a Head's cross-vertical task is live when accepted. For an AH's pending cross-vertical request (FR-XV-03), FCOs become additional org-wide eligible readers/deciders; existing target Head/AH recipients remain eligible. The atomic first-decision-wins rule settles races, so no duplicate approval stage is introduced and no existing Head/AH responsibility is removed.
- FCO approval does not apply to ordinary same-vertical tasks. FC receives no approval, escalation, task-management or Admin capability. No FCO→FC path.
- FCO tracking is a read model over pending/decided approval requests and live cross-vertical task progress. Report pending/accepted/rejected outcomes and elapsed time since request/task creation; do not label work overdue without an explicit due date. Outstanding dependencies are pending target-vertical decisions and incomplete live cross-vertical work. No task-to-task dependency or due-date model is currently evidenced in the audited schema.
- FCO AH-contact lookup is a deliberate open scope: an FCO may look up active AH names and phone numbers for any single vertical they select, whether or not the FCO has an existing task or escalation in that vertical. Each request contains exactly one vertical ID; there is no bulk lookup or all-AH list. Return only active AH names and phone numbers for that vertical. FC is denied. No existing audit/event log fits: `authorization_denial` records denied attempts only, while `task_history` is tied to task changes. Add a dedicated access table in S1b recording the FCO, selected vertical ID and lookup time; never store or log phone numbers in that record. Heads directory contacts remain organization-wide as specified.
- Notification event types remain free-text as in migration `0008_notifications.sql`; it has no event-type CHECK. Prefer one consolidated forward-only notification migration, included with S2c migration `0033_festival_tasks.sql`, for the festival-task subject FK and exactly-one-subject constraint, plus any event-type CHECK/enum update found in the S1a Step 0 audit. Avoid repeated notification-table rebuilds. If the audit confirms no event-type CHECK/enum, the new event labels need no DB vocabulary migration.
- “Remind” means an explicit in-app nudge to the relevant Head/AH, staged as a notification using existing in-app/push preference and deduplication behavior. It is not phone-contact only. See Known limitations: no scheduled/recurring reminders.
- Add direct FC/FCO announcement publication using an announcement-audience join table. A publication to “all verticals” snapshots every vertical existing at publication by inserting one audience-vertical row per vertical; later-created verticals are not retroactively included. Feed visibility and initial recipient selection use that snapshot. A user belonging to multiple targeted verticals receives one notification.
- Formal escalation is a task-linked record and separate lifecycle, not a task-state or approval-state mutation. Eligibility is limited to PENDING cross-vertical approval requests and live, not-completed cross-vertical tasks only. The escalator must be an involved Head/AH under the existing workflow; no escalation from FC or to FC.

## Ordered slices

Every backend slice is independently testable and committed, with positive and negative server permission tests plus slice-specific regression cases. Run focused tests and then the full backend suite (`.venv\Scripts\python.exe -m pytest -q`) at the end of **each backend slice**. Backend work comes first; escalation is the last backend work. Frontend slices follow backend APIs. No implementation starts until approved.

### S1a — Role model, default-deny authorization, and task ineligibility

**Feature scope:** SPEC §8; role restrictions from §§4.5, 5.7. **SRS:** FR-ROS-01/02, FR-AUT-01/02/04/05/06.

**Step 0:** Before implementation, grep every role enum, role CHECK, OpenAPI role schema, TypeScript role union, notification event/subject CHECK, and role-gate fall-through. Findings are recorded in `PROGRESS.md`. Migration `0016_roster_integrity.sql` has both a role CHECK and a `BEFORE INSERT` `person_new_guards` trigger on the temporary rebuild table; the repository trigger grep found no person update trigger. Do not edit old migrations. `backend/__main__.py` uses `VALID_ROLES` for CLI roster/seed display and has no roster-actor authorization gate.

**Files:** Add `backend/db/migrations/0031_fcfco_roles.sql` as a new forward-only migration, rebuilding the constrained SQLite person table to allow FC/FCO and preserving data, constraints, indexes and FKs. Recreate the widened role CHECK and insert guard; preserve/recreate any applicable person insert/update triggers found by the full trigger audit (none currently found beyond the 0016 staging insert guard). Modify `backend/roster.py`, `backend/api/matrix.py`, and `backend/__main__.py`. Add `tests/test_migrations_fcfco_roles.py`, `tests/test_api_fcfco_authorization.py`, and FC/FCO cases in each relevant service test module listed below; extend `tests/test_api_authorization_matrix.py`, `tests/test_roster.py`, `tests/test_api_cli.py`, and existing vertical-task assignment tests.

**DB/API:** Permit zero `person_vertical` rows for FC/FCO; require `reports_to IS NULL` during roster validation and persistence. Roster CSV import accepts FC/FCO rows with empty verticals and no `reports_to`, and rejects FC/FCO rows naming a manager. CLI role summaries display FC/FCO through `VALID_ROLES`. Enforce only the common signed-in routes and role-scoped festival-task routes listed above; default-deny every other existing route for FC/FCO. Never permit FC as assignee. Permit FCO as assignee only through S2c's FC festival-task service; reject FCO on existing vertical task creation/assignment paths.

**Tests:** Migration tests prove valid FC/FCO inserts succeed (with no vertical and NULL `reports_to`), invalid role inserts remain rejected by the CHECK/trigger, applicable trigger definitions survive the rebuild, and data plus `PRAGMA foreign_key_check` remain valid. Roster CSV tests cover empty verticals/no manager acceptance and manager rejection; CLI tests show FC/FCO in role summaries. Add paired FC/FCO refusal tests for the role gate in each of `backend/approvals.py` (`tests/test_approval_service.py` and API coverage), `backend/proposals.py` (`tests/test_proposal_service.py`), `backend/review.py` (`tests/test_review_service.py`/`tests/test_api_review.py`), `backend/tasks.py` (`tests/test_task_service.py`/API coverage), `backend/team.py` (`tests/test_team_api.py`), `backend/visibility.py` (`tests/test_api_visibility.py`), and `backend/system_control.py` (`tests/test_system_control.py`). For `backend/__main__.py`, there is no roster-actor role gate to refuse; test correct FC/FCO CLI display instead. In `approvals.py`, S1a denies both roles; S2a may later add only the planned FCO cross-vertical approval path. FC/FCO access each applicable allowlisted route and are denied every other currently registered route except role-scoped festival-task/AH-contact routes reserved for later slices; do not require those routes to exist yet. FC is refused as assignee everywhere, and FCO is refused on every existing vertical task path. Existing roles, Admin surfaces, memberships, reports-to and assignments remain unchanged. Migration history is forward-only, with no downgrade/up/down test or rollback migration.

### S1b — Backend overview, directory, and auditable AH lookup

**Feature scope:** SPEC §§4.2–4.3, 5.2 items 1–5. **SRS:** FR-AUT-01/02, NFR-SEC-03.

**Files:** Add `backend/db/migrations/0032_fco_ah_contact_lookups.sql` as a forward-only migration creating a dedicated access table with actor FCO ID, selected vertical ID and lookup timestamp (no phone/content columns). Modify `backend/visibility.py`, `backend/api/handlers.py`, `backend/api/read_models.py`, `backend/api/serializers.py`, and `backend/dashboards.py` as necessary. Add `tests/test_migrations_fco_ah_contact_lookups.py` and `tests/test_api_fcfco_directory.py`; extend `tests/test_api_verticals.py`, `tests/test_api_manager.py`, and authorization matrix tests.

**Migration numbering:** The repository's highest existing migration is `0030_task_assignee_assigned_by.sql`; `0031` is already reserved for S1a role constraints, so `0032` is the next free number for S1b. Renumber later planned migrations in execution order: S2c `0033`, S3 `0034`, and S4a `0035`.

**API/data:** Add FC high-level overview (vertical and responsible Head; aggregate progress only) and organization-wide Heads directory including phone. Add an FCO AH-contact lookup requiring exactly one selected vertical ID, returning only active AH names and phone numbers. This access is deliberately open across any selected vertical; it is not restricted to the FCO's coordination cases. Record who looked up which vertical and when, with phone numbers excluded from logs. Do not expose internal tasks or individual volunteer activity to FC.

**Tests:** FC/FCO positive overview and Heads directory reads, no vertical membership required; FCO lookup of any one selected vertical returns active AH name/phone and writes a row in the dedicated S1b access table with actor/vertical/time; FCO request with multiple/no vertical IDs is rejected; inactive AH excluded; FC denied the lookup; verify the access table and logs contain no phone numbers; other roles denied FC/FCO-only read models; existing visibility and manager behavior preserved.

### S2a — Backend FCO approval authority

**Feature scope:** SPEC §§5.2, 5.4, 5.7, 10. **SRS:** FR-XV-02..06, FR-AUT-01/02/06, FR-NOT-01/04/05.

**Files:** Modify `backend/api/matrix.py`, `backend/api/handlers.py`, `backend/approvals.py`, `backend/notification_events.py`, `backend/notification_delivery.py`; add `tests/test_api_fcfco_approvals.py`; extend `tests/test_approval_service.py`, `tests/test_api_approvals.py`, `tests/test_api_authorization_matrix.py`, and notification tests.

**DB/API:** No new table expected. Extend list/read/decision authorization for active FCOs on pending AH cross-vertical requests only; retain existing target Head/AH recipients, atomic decision, actor/time history, dedupe, first-decision-wins and Admin behavior. FCO decisions notify the requester and target vertical Head/AHs; notification content identifies the deciding FCO by name. No FCO access to ordinary same-vertical approvals.

**Tests:** FCO positive list/read/approve/reject; FCO denied same-vertical task approvals/task edits; FC/Volunteer denied; original Heads/AHs still decide; concurrent/late decisions preserve first-decision-wins; Head-authored direct go-live and Admin behavior unchanged; decision notification names FCO and reaches requester plus target Head/AHs once.

### S2b — FCO decision/dependency/delay tracking read model and nudges

**Feature scope:** SPEC §5.2 items 8–10, §5.3 item 7. **SRS:** FR-XV-06, FR-AUT-01/02/06, FR-NOT-01/04/05/07.

**Files:** Add read-model/API query logic in the appropriate backend module (prefer `backend/approvals.py` or a focused coordination read-model module) and routes in `backend/api/handlers.py`/`backend/api/matrix.py`; extend `backend/notification_events.py` only for explicit nudge events. Add `tests/test_api_fcfco_tracking.py` and notification tests.

**API/read model:** FCO-only list of pending, approved and denied cross-vertical requests with decision actor/time; outstanding pending decisions; live incomplete cross-vertical work with aggregate progress and elapsed time since creation. Return no volunteer names/contacts. Allow an explicit in-app nudge to the target Head/AHs for a pending request or outstanding cross-vertical dependency; record who nudged and when using existing audit/event conventions. FCO may use the deliberate open S1b lookup for any one selected vertical, returning active AH names and phone numbers only; each request names exactly one vertical and is access-recorded without phone numbers.

**Tests:** Positive FCO reads across verticals and can nudge an eligible outstanding item; FC/Head/AH/Volunteer cannot use FCO-wide tracking/nudge routes unless already authorized for the corresponding existing operation; no volunteer-level details; approved/denied and completed work leave the outstanding set; nudge notification is deduplicated and respects existing delivery preferences.

### S2c — FC festival-task assignment

**Feature scope:** SPEC §§4.1 item 6, 4.5, 4.6, 5.8, 8, 10–11. **SRS:** FR-AUT-01/02/04/06, FR-TSK-11, FR-NOT-01/04/05/07.

**Schema decision:** The existing `task` table cannot safely represent a vertical-less festival task: `source_vertical_id` and `responsible_vertical_id` are both `NOT NULL` foreign keys and task checks require INTERNAL tasks to have one vertical or CROSS_VERTICAL tasks to have two distinct verticals. It is also coupled to proposal/manual origins, approval state and the vertical task lifecycle. Making those fields nullable or widening that lifecycle would weaken existing invariants. Prefer a separate additive `festival_task` table with a single assignee and a separate append-only `festival_task_history` table; do not insert these tasks into `task` or `task_assignee`.

**Files:** Add `backend/db/migrations/0033_festival_tasks.sql` as a forward-only migration for `festival_task`, `festival_task_history`, and notification subject support. Add a focused festival-task service module. Modify `backend/api/matrix.py`, `backend/api/handlers.py`, `backend/notification_events.py`, and `backend/notification_delivery.py`. Add API/service/migration/notification tests such as `tests/test_festival_tasks.py` and `tests/test_api_festival_tasks.py`.

**Routes and permissions:** FC-only `POST /festival-tasks` creates and assigns, and `GET /festival-tasks/assigned-by-me` returns only tasks created by that FC. Active Head/FCO assignee-only `GET /festival-tasks/assigned-to-me` lists their received festival tasks; `POST /festival-tasks/{task_id}/status` updates only the caller's own assigned task; FC-only `POST /festival-tasks/{task_id}/cancel` cancels only an unfinished task assigned by that FC. Both operations read current status and perform the conditional update, history append, and notification staging in the same write transaction; whichever transaction commits first wins, and the loser rechecks current state and is refused if no longer eligible. These are explicit role-scoped additions to the S1a default-deny allowlist; they do not grant access to any vertical task route. There is no re-assignment route or re-assignment operation.

**Assignee validation:** Accept active Heads and active FCOs only. Reject inactive accounts, self, AH, Volunteer, Admin, FC, missing users and unknown users. FCO assignment is permitted only via this FC path; all existing vertical-task APIs continue to refuse FCO as an assignee. FC can never be assigned a festival task.

**Status, cancellation, history, and notifications:** Festival-task statuses are `NOT_STARTED`, `IN_PROGRESS`, `COMPLETED`, and `CANCELLED`. Assignees may advance their own task through the existing valid work-status transitions, but cannot update any task once cancelled. The assigning FC may cancel only their own task while it is neither `COMPLETED` nor already `CANCELLED`; the cancel request may include an optional nonblank reason. Cancellation is terminal for the assignee and does not add edit or re-assignment routes. Record assignment actor, assignee, assignment time, and every status/cancellation change's old/new value, actor, time, and optional reason in append-only festival-task history. Notify the assignee on assignment and on FC cancellation; notify the assigning FC on meaningful assignee status changes. Reuse `FESTIVAL_TASK_STATUS_CHANGED` for cancellation; add no new event type. Respect existing preference, retry and dedupe behavior. The notification migration adds festival-task subject support while preserving its exactly-one-subject invariant.

**Tests:** Add a concurrency test racing an assignee status update (including completion) against the assigning FC's cancellation; assert one commit wins, the other observes current state and is refused, with exactly one corresponding history transition and notification. FC positive create/list, sees only tasks they assigned, and can cancel their own eligible task with or without a reason. FC cannot cancel another FC's task, a completed task, or an already cancelled task; Head/FCO/AH/Volunteer/Admin cannot cancel. After cancellation the assignee cannot change status, but their assigned-to-me list still includes the task marked `CANCELLED`. Verify cancellation history actor/time/reason and assignee notification, reusing `FESTIVAL_TASK_STATUS_CHANGED`. Retain FC negative self/other-FC/AH/Volunteer/Admin/inactive target, reassign, status-update, and vertical task detail/API access. Head/FCO positive read and status update only for their own noncancelled received task; negative other-assignee access, create/reassign, and vertical-task assignment via FC path. Validate status transitions, actor/time/history and no task-table rows. Verify assignment/status notifications, denied requests, dedupe/retry, preferences, and all existing task/notification regressions. No edit or re-assignment route. Run focused tests then full backend pytest for S2c.

### S3 — Backend targeted announcements, audience feed, and sender history

**Feature scope:** SPEC §§4.4, 5.6, 10. **SRS:** FR-NOT-01/04/05/06, FR-AUT-01/02, NFR-CON-02.

**Files:** Add `backend/db/migrations/0034_fcfco_announcements.sql` as a new forward-only migration, including an announcement-audience join table keyed by announcement and vertical. Modify `backend/api/matrix.py`, `backend/api/handlers.py`, `backend/notification_events.py`, `backend/notification_delivery.py`; add an announcement publication/read service if needed. Add `tests/test_api_fcfco_announcements.py`, `tests/test_fcfco_announcement_fanout.py`, `tests/test_fcfco_announcement_feed.py`, and migration tests; extend `tests/test_announcement_fanout.py`.

**DB/API:** Persist sender/content/publication time and one join row per target vertical. One/multiple selections create corresponding rows. “All verticals” expands to a snapshot of every current vertical at publication. Provide a feed read endpoint scoped to vertical membership and a sender’s sent-announcements view for FC/FCO; sender history returns only announcements authored by that caller. Stage one in-app/push notification per distinct active member of the audience verticals; audience rows and staged notifications make subsequent delivery retries stable. Existing proposal-based Head/AH announcements retain behavior.

**Tests:** FC/FCO publish one/multiple/all; feed visible to audience members and excluded for non-members; new vertical after an all-target publication is excluded; sender can read own sent list and cannot read another sender's list; duplicate membership yields one notification; retry doesn't duplicate; invalid/empty/unknown vertical audiences denied; Head/AH announcement flow unchanged; FC/FCO cannot use task/admin routes.

### S4a — Escalation record and eligibility/read APIs (first escalation backend slice)

**Feature scope:** SPEC §5.5 steps 1–5, 8; §5.7. **SRS:** FR-XV-03..06, FR-AUT-01/02/06.

**Files:** Add `backend/db/migrations/0035_fcfco_escalations.sql` as a new forward-only migration and a focused escalation service module. Modify `backend/api/matrix.py` and `backend/api/handlers.py`. Add `tests/test_fcfco_escalation_service.py`, `tests/test_api_fcfco_escalations.py`, and migration tests.

**DB/API:** Store task/request link, escalation reason, raiser, status, timestamps, handler and append-only actions. Only involved Head/AH may escalate a PENDING cross-vertical approval request or a live, not-completed cross-vertical task. Exclude same-vertical, denied, completed, canceled, or otherwise non-live tasks. FCO inbox/read returns original task plus relevant history and reason. No task/approval status mutation and no FCO→FC route.

**Tests:** Eligible actors can raise; unrelated actor, FC, Volunteer, and FCO cannot raise; FCO can read eligible escalation and raiser can see its status; ineligible task/request states are refused; original task and approval state stay unchanged; actor/reason/time/status are retained; sensitive volunteer details are excluded.

### S4b — Escalation handling lifecycle and notifications (last backend slice)

**Feature scope:** SPEC §5.5 steps 6–9, §§5.7, 10. **SRS:** FR-XV-06, FR-AUT-01/02/06, FR-NOT-01/04/05.

**Files:** Modify escalation service, `backend/api/matrix.py`, `backend/api/handlers.py`, `backend/notification_events.py`, and `backend/notification_delivery.py`; extend escalation API/service tests and add notification tests.

**DB/API:** Authorized FCO can advance neutral statuses (`Received`, `Under Review`, `Coordination in Progress`, `Resolved`), record coordination actions, and take the existing eligible cross-vertical approval decision where applicable. Raise notifications to FCOs and meaningful status updates to raiser/relevant Heads/AHs using existing preferences and dedupe. No escalation from FCO to FC.

**Tests:** FCO positive lifecycle/coordination/decision where applicable; non-FCO and FC cannot handle; invalid transitions refused; approver and action actor/time retained; task/approval state changes only through the existing approval decision service; notification delivery/retry/idempotency and recipient privacy verified. This is the final backend slice; run the full backend suite at its end.

### S5a — Frontend role foundation and API contracts

**Feature scope:** SPEC §§8–9; S1 backend APIs. **SRS:** FR-UI-02..08.

**Files:** Modify `app/src/roles/roleConfig.ts`, `app/src/navigation/RootNavigator.tsx`, `app/src/api/contract.ts`, `app/src/api/validators.ts`, `app/src/dashboard/dashboardApi.ts`; add focused API client modules. Extend role-config, navigation, and API tests.

**UI/API:** Add FC/FCO role keys and only expose actions supported by the approved API contracts. Keep task/Admin screens absent for FC/FCO; do not rely on navigation as backend security.

**Tests:** FC/FCO role parse and API schemas; allowlisted common navigation; restricted actions absent; existing role navigation unchanged.

### S5b — Frontend overview, directories, announcements, and FC task assignment

**Feature scope:** SPEC §§4.2–4.4, 4.6, 5.2 items 1–5, 5.6, 5.8, 9. **SRS:** FR-UI-02..08.

**Files:** Add a forward-only FC-only `GET /festival-tasks/assignees` read returning active Head/FCO id, name and role (no contact fields); extend `backend/festival_tasks.py`, `backend/api/handlers.py`, `backend/api/matrix.py`, and route/API authorization tests. Add overview, Heads directory/contact, announcement/feed/sent-history, and festival-task create/list/detail/status screens; extend `RootNavigator.tsx`, role home, festival API client/contracts and relevant app screen/API tests.

**Tests:** FC overview, directory, announce flow, create festival task and list only FC-assigned tasks; FC assignee lookup returns only active Heads/FCOs and is denied to other roles; Heads/FCO list and update only received festival tasks, with no reassignment UI; FCO can select one vertical and view its active AH name/phone list; audience feed and own sent history; role access and non-audience behavior; existing screens regressions.

### S5c — Frontend FCO coordination, tracking, approval, and escalation

**Feature scope:** SPEC §§5.2–5.5, 9–10. **SRS:** FR-XV-02..06, FR-UI-02..08.

**Files:** Add coordination/tracking, approval and escalation inbox/detail/action screens and clients; extend `RootNavigator.tsx`, approval badges/deep links and `app/__tests__/screens/*`/`app/__tests__/api/*`.

**Tests:** FCO sees pending/decided requests, outstanding items and elapsed age; can approve/reject eligible cross-vertical request, nudge relevant Head/AHs in-app, and track escalation status. FC cannot see FCO screens/actions; existing Head/AH approvals remain usable.

## Checks and commands

- At the end of **each backend slice S1a, S1b, S2a, S2b, S2c, S3, S4a, S4b**, run focused tests and then `.venv\Scripts\python.exe -m pytest -q`; record exact command and actual result in `PROGRESS.md`. Also run `.venv\Scripts\ruff.exe check .`, `.venv\Scripts\mypy.exe`, and the repository's OpenAPI check after affected slices; confirm the exact OpenAPI CLI invocation before relying on it.
- Frontend checks for S5a/S5b/S5c: prepend the existing fnm Node 24.16.0 installation directory to PATH; from `app`: `npm test -- --runInBand`, `npm run lint`, `npm run typecheck`.
- No check was run during audit/planning. Each implementation slice records exact commands and observed outcomes in `PROGRESS.md`.

## Regression risks and controls

- Role CHECK rebuild may lose FK/index/trigger details: forward migration tests inspect constraints, memberships, reports-to and rows.
- Authorization matrix is exhaustive: use S1 step 0 grep, update route maps/tests and enforce at service boundaries.
- FC/FCO empty vertical membership and null reports-to must not cause accidental denial on explicitly allowed reads. FC must never be an assignee; FCO assignment must remain exclusive to S2c and must never leak into vertical task paths. Festival tasks must remain isolated from vertical task state and history.
- Directory expands access to contacts: expose the FC Head directory and the deliberately open FCO lookup of active AH names/phones within one caller-selected vertical; require one vertical per request, deny FC, record actor/vertical/time access without phone numbers, and include no task/message/volunteer payloads.
- FCO approval must preserve target Head/AH eligibility, direct Head go-live, atomic first-decision-wins, actor/time audit and notifications naming the FCO.
- Tracking must distinguish unresolved approval/work and elapsed age from a true overdue deadline; do not fabricate dependency or deadline data.
- Announcement audience snapshot, membership fan-out and feed reads must agree; multi-vertical membership and retries must not duplicate notifications or leak non-audience records.
- Escalation eligibility is limited to pending cross-vertical requests and live, not-completed cross-vertical tasks; escalation state must not mutate task/approval state.
- Admin functions, roster assignments, and existing roles remain unchanged; regression tests cover each.

## Known limitations

- No scheduled or recurring reminders are included. “Remind” is an explicit in-app notification nudge, optionally delivered by the existing push channel under current preferences.
- The audited task schema has no explicit task-to-task dependency edges or due-date field. S2b can report pending approvals, incomplete live cross-vertical work, and elapsed time since creation; it must not call a task overdue or claim an unrecorded dependency. If true dependency/overdue reporting is required, add an explicitly approved dependency/due-date data model before implementation.
- “All verticals” is a publication-time snapshot: verticals created later do not become part of an existing announcement.

## Open questions

None blocking the amended plan. The human must approve these integration choices before implementation; stop if source inspection or tests reveal a conflict with the SPEC or SRS.
