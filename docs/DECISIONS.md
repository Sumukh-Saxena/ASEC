# ASEC — Approved Decision Log

This log preserves implemented engineering decisions and owner-approved changes. The SRS remains the requirements baseline. The decisions in sections E–G are explicit owner approvals; sections A–D record earlier delegated choices and unresolved wording notes. Current behavior and supersessions are called out below.

## A. Phase 6 decisions (approved for implementation)

| ID | Decision | Why |
| --- | --- | --- |
| OD-REV-1 | Accept materializes the task or announcement in the same transaction (task row, assignee rows, history row, attributes, affected verticals; or the announcement row). Phase 7 only adds the volunteer lifecycle. | FR-REV-05 requires exactly one entity; leaving an ACCEPTED proposal without one is an illegal state. |
| OD-REV-2 | Name resolution stays inside the **source vertical** (Phase 5 DC-6 unchanged). The reviewer fixes cross-vertical assignees by direct roster selection (`MANUAL` route). | Matches FR-PRP-10 and the pinned tests; the manual route removes the practical problem without changing a pinned rule. |
| OD-REV-3 | Revision-keyed assignee storage: new table `revision_assignee` in migration 0015 (routes MENTION, NAME_MATCH, MANUAL). Original `proposal_assignee` rows are never changed or deleted. | FR-REV-03 and Figure 6: the original generated version stays unchanged; evaluation data (FR-REV-08) needs both. |
| OD-REV-4 | `ptype` (task vs announcement) is **immutable** during review. To change it, reject and repost. | A task and an announcement have different shapes and audiences; the SRS field list omits it. Low cost, prevents odd states. |
| OD-REV-5 | Announcement audience uses provisional scope tokens `VERTICAL` (sender is a Head) and `AH_VOLUNTEERS` (sender is an AH), with `audience_vertical_id` = source vertical. The AH is derived from the proposal's primary message sender. Structured columns come with PB-6. | Keeps the Head/AH distinction FR-REV-10 requires without inventing identifiers inside free text. |
| OD-REV-6 | `task.creator_id` = the primary message sender (reviewer of record). An Admin accepting on their behalf is recorded as the actor in `task_history` and `proposal_decision`. | If the Admin became creator, the AH would lose notifications and management of their own task. A deliberate reading of FR-TSK-01; SRS wording to be clarified. |
| OD-REV-7 | For an AH-raised cross-vertical task, the accept transaction creates the `approval_request` and recipient snapshot; the decision logic stays in Phase 8. An empty recipient set blocks the accept. | FR-XV-03; avoids a hidden task that can never be approved. |
| Misc | AH-raised versus Head-raised follows the **sender's** role, not the accepting Admin's. An edit that changes nothing is rejected. A cleared description is stored as NULL. `accept_proposal` also checks `expected_revision_number`. Admin token is `Admin`, configurable and case-insensitive. Isolate the "EXPLICIT stores people_needed = 1" mapping in one helper so PB-3 can change it in one place. | Consistency and safety. |

## B. Open PB items, decided so later phases are not blocked (implement in the order of section C)

| ID | Decision | Why |
| --- | --- | --- |
| PB-1 | Adopt the **clock-driven settle-then-assign** design: per-group clock (live = receipt time, replay = replay time); a message is settled when `clock ≥ t + C`; assign only settled messages sorted by (event time, source message ID); close when `clock ≥ e + C`; late only if the bucket it would have joined has already closed. Add the scheduler that advances the clock. | The current code breaks FR-BKT-06 and never closes buckets in a live run. This is the only design that satisfies both. |
| PB-2 | Bucket time = valid event time, else receipt time with a stored marker; stored event time is never overwritten. Replay importer takes an explicit time zone (default Asia/Kolkata for the WhatsApp sample). A naive timestamp from live Discord is a recorded error, not a silent skip. | FR-BKT-01 (every message in exactly one bucket) and no silent loss. |
| PB-3 | Rebuild the task tables once: EXPLICIT tasks store `people_needed` NULL; `task_assignee` gets a surrogate id and a **partial unique index on active rows** (not denied, not cancelled) so a person can be re-added after a denial; keep the separate `cancelled` flag on assignee records; INTERNAL tasks store `responsible_vertical_id` = source vertical (NOT NULL). | Removes four real modelling errors before Phase 7 builds on them. |
| PB-4 | **Keep SQLite** for the MVP (WAL, `BEGIN IMMEDIATE`, one backend host). Revisit PostgreSQL only if workers move to separate hosts or sustained writes exceed what one host handles. Update the SRS figure note. | The SRS mandates no database, load is 60–120 msg/min, and PostgreSQL adds operations work on a laptop or Colab-adjacent deployment. |
| PB-5 | Role vocabulary: `Admin`, `Head`, `AH`, `Volunteer` with a CHECK; `reports_to` becomes a foreign key; `phone` and `roll_number` NOT NULL; one role per person for the MVP (the roster in the SRS has a single role). Do this in the same rebuild window as PB-3, before any roster load. Migration 0031 later widens the CHECK to add `FC` and `FCO` (owner decision 2026-12-12; see §E); FC/FCO rows must have no `reports_to`. | The roster is not loaded yet, so this is cheap now and costly later. |
| PB-6 | Structured announcement audience: `audience_type` in (`VERTICAL`, `AH_VOLUNTEERS`) plus nullable `audience_ah_person_id`. Phase 6's provisional tokens map one-to-one. Do before notification fan-out. | Needed for FR-NOT audience delivery. |
| PB-7 | Limit `predecessor_bucket_id` to late buckets (the SRS only asks for that link) and drop the fallback chain. Do inside the PB-1 work. | Avoids buckets being read as conversations. |
| Relevance retrofit | **Approved**: relevance requests get opaque handles and the same markup rewriting as Phase 5; no real Discord ID leaves the backend. Do before any live data or hosted model. | EIR-03 and NFR-SEC-04; consistency between the two AI stages. |
| Eligibility across verticals | Default **ON**: an AH or Head's message produces a proposal only if the sender belongs to the group's vertical. Heads-and-AHs-only groups stay unmapped until a design for them exists. | AH authority is limited to their own vertical. |
| Retention and training | Default: **archive only** (superseded by DR-07); do not use festival chat for model training until a consent decision exists. This one is the owner's to change. | Privacy and consent; the SRS says "archived", not "training". |

## C. Order of work

1. Phase 6 (review service) with 0015.
2. Small slices: relevance retrofit and eligibility default.
3. One schema window: PB-3, PB-5 and PB-6 (rebuild migrations, before the roster is loaded).
4. Phase 7 (tasks), Phase 8 (cross-vertical).
5. PB-1, PB-2, PB-7 with the clock scheduler, then the Discord adapter.
6. Phase 9 (notification delivery), Phase 10 (API, dashboards, evaluation and benchmark).

## D. SRS wording for the owner to fix (nothing here is changed by agents)

"Section 12" reference that does not exist · roll number "fallback" vs primary credential · assignee "cancelled" value · who may cancel a task (FR-TSK-08 vs FR-TSK-16/matrix) · Admin status rights · the ≤ 30 s target (bucket wait alone is 17–32 s) · invalid-proposal handling (FR-PRP-05 vs EIR-03) · task type vs responsible vertical · name matching only in the source vertical · the clock for "closed when e + C has passed" · sender role missing from the AI input · availability ≥ 99% vs Colab best effort · candidate models too large for one Colab-class GPU · "archived" vs "transfer for training" · FR-TSK-01 "creator is the reviewer who accepted" (OD-REV-6 reading) · bucket state for a two-stage pipeline · announcement audience.

## E. FC/FCO role extension (owner-approved)

FC/FCO roles (owner decision, 2026-12-12): FC and FCO are added as organisation-wide roles per docs/fcfco/SPEC.md, additive to Admin/Head/AH/Volunteer. The FR-AUT-04 matrix rows and the four existing roles are unchanged. SRS text was reconciled on 22 Dec 2026: FR-PM-09 is promoted to MVP under §3.9, FC/FCO roles and visibility exceptions are listed in §1.4/§2.3/§6.5, and the FC/FCO cross-vertical, notification and UI additions are noted in §3.7/§3.8/§3.10.

CR1-CR4 (owner decision, 2026-12-13): changes to cross-vertical task creation, Head task creation and My Team task visibility, as listed in docs/CHANGE_REQUESTS.md. These are approved exceptions to FR-AUT-04/FR-XV/FR-TSK baseline behaviour.

## F. Dec 2026 owner-approved architecture and workflow changes (2026-12-24)

Approved for implementation in Slices 0–6. Reconciled in `docs/SRS.md` and `docs/CHANGE_REQUESTS.md`.

| ID | Decision | Details / Supersedes |
| --- | --- | --- |
| OD-F-0 | Per-fest config & dormant AI | One deployment and database per fest (no multi-tenancy). Festival, domain, public URL, guild ID and Discord/Firebase settings are deployment configuration (`docs/DEPLOYMENT.md`). LLM pipeline code and tests stay dormant; do not run `run-live` or configure AI. |
| OD-F-1 | Per-vertical manager (`person_vertical.reports_to`) | Supersedes PB-5's `person.reports_to`. One role per person across all verticals; only `AH` and `Volunteer` may hold multiple verticals. A manager must hold the required role (`Volunteer -> AH`, `AH -> Head`) and belong to that same vertical. Add `created_at` to `person_vertical`. CSV `reports_to_roll_number` may list several managers; each vertical must resolve to exactly one valid manager. Announcements and My Team are scoped to the vertical. |
| OD-F-2 | Google sign-in (Firebase Auth) | Supersedes Discord OTP login (FR-ROS-03, EIR-04, NFR-SEC-06). Backend verifies Firebase ID token using `google-auth` (not `firebase-admin`). Require `sign_in_provider == "google.com"`, `email_verified == true`, domain == `ALLOWED_EMAIL_DOMAIN`, and `email == lower(roll_number) + "@" + ALLOWED_EMAIL_DOMAIN`. Save `google_uid` and Google account display name at first sign-in. Unknown person receives `"Ask your AH to add you"`. Remove OTP endpoints. Dev-only login is default off, refused when `ASEC_PRODUCTION=true`, requires `ASEC_DEV_LOGIN_SECRET`, accepts loopback clients only, and rejects requests carrying forwarding headers. |
| OD-F-3 | Dynamic volunteer roster (AH-managed) | Supersedes fixed-roster assumption for volunteers (FR-ROS-01/02). CSV holds leaders (volunteers optional); `discord_user_id` is optional. Only AHs add volunteers from the team menu into their own vertical with themselves as manager, using **name and roll number only**; `phone` is nullable and collected later from the volunteer (OD-F-7). Existing volunteer: attach to the vertical, keep saved details, show the AH the saved name, and notify the first AH (earliest `person_vertical.created_at`). Existing non-volunteer or phone held by another active person: reject. Phone uniqueness applies to active people only; reactivation that would collide asks for a new phone. AHs remove only their own volunteers per vertical (Admin can fix others through backend/CLI only; no Admin UI); unassign unfinished tasks in that vertical; a task left with zero assignees stays `ACTIVE`, creator notified, never marked completed. Removing the last vertical sets `active = 0` and revokes sessions. Never hard-delete; re-adding reactivates. |
| OD-F-4 | FCO vertical task assignment | FCOs may assign EXPLICIT tasks to AHs/volunteers, or OPEN tasks (claimable by volunteers only), in any vertical as `INTERNAL` tasks of that vertical. Heads of that vertical are notified but cannot edit, reassign, or cancel FCO-created tasks. Includes FCO task creation UI. |
| OD-F-5 | Connect Discord OAuth2 (optional) | Self-service `identify` scope OAuth2 with single-use state (10-minute TTL), `DISCORD_CLIENT_SECRET` backend-only. The step is optional and skippable, with a permanent warning that nothing depends on linking. Callback page shows the ASEC name and roll number and requires explicit confirmation before linking. Check membership in `DISCORD_GUILD_ID`. One Discord account per person; no disconnect, no overwrite. Extend `roster-correct` to both set and clear a Discord ID for Admin fixes (backend/CLI only). Notifications must not fail for people with no Discord ID. |
| OD-F-6 | `/task` Discord slash command | Options in order: `description` (required), `assignees` (one optional comma-separated string of user mentions; no app-level count limit; accept only `<@id>` or `<@!id>`; resolve by linked Discord ID; ignore duplicates), `people` (optional integer; blank = unlimited; rejected when `assignees` is given), `vertical` (guild choices; required if caller has multiple verticals, always for FCO). AH, Head, FCO only. Blank `assignees` means OPEN. Any plain text, role mention, unlinked or ineligible person creates nothing, names each invalid input, echoes the description, and explains unlinked people can be assigned in the app. Cross-vertical follows existing approval rules and is rejected with a clear reason when named assignees are not allowed. Replies stay within Discord's message limit. HTTPS interactions endpoint with Ed25519 signature verification, ephemeral/private replies, within 3 s, idempotent on interaction ID, reusing the task service. |
| OD-F-7 | Volunteer phone onboarding and leave requests (2026-12-24) | New SRS IDs FR-ROS-07 (leave request: relevant AH solely decides, blocked while unfinished work exists; pending request closed if membership is removed by any route) and FR-ROS-08 (phone step after optional Connect Discord, required before continuing, default country code `+91`, active-only uniqueness, `"No number yet"` until saved). New UI IDs FR-UI-09 (FCO task creation screen), FR-UI-10 (optional Connect Discord step/warning), FR-UI-11 (phone step, My Team/FC/FCO phone display, tap member -> `"Call"` opening dialer with no `CALL_PHONE` permission). |

## G. Android synthetic sandbox transport

The owner approved a narrow exception to NFR-SEC-06 for Android debug builds reaching `http://localhost:8765` through `adb reverse tcp:8765 tcp:8765`. The deployment must be explicitly marked as testing, use a verified synthetic database, and bind its backend exclusively to loopback. Development authentication requires the configured secret and rejects requests from non-loopback clients or with forwarding headers. The sandbox uses simulated or disabled integrations and no production credentials.

Production and deployed staging require HTTPS. Release builds exclude the HTTP exception and the development identity selector. Global cleartext and unrestricted LAN access are prohibited.

## H. Ingestion behavior carried forward

- **Replay partial success (owner decision, 2026-10-21):** one transaction per input record. A record-local validation or constraint failure is `REJECTED` and rolls back only that record; earlier/later records can remain durable. A systemic failure aborts and reports the durable prefix; retry remains idempotent.
- **Duplicate delivery:** duplicate source identity is a pure no-op, including no implicit source-group registration or evidence writes.
- **Unclassified flag:** the policy for clearing `UNCLASSIFIED` after recovery remains unresolved and is not inferred from a successful later classification. See [Known gaps](KNOWN_GAPS.md).

## Supersession notes

- OD-F-2 supersedes the historical Discord OTP sign-in decisions in `OWNER_ANSWERS.md` and the old FR-ROS-03/EIR-04 wording. Firebase Google Sign-In is current; retained OTP rows exist only for compatibility, revocation and restoration.
- OD-F-0 and the current managed profile workflow supersede phase-era service startup and configuration instructions. Use [Deployment](DEPLOYMENT.md) and [Operations](OPERATIONS.md); the AI subsystem remains dormant.
- The owner’s NFR-SEC-06 Android debug exception in section G is current. It does not change HTTPS requirements for production or deployed staging.

## Canonical tasks, leadership directory and explicit coordination

The recovery requirements supersede the earlier FC/FCO assignment and approval decisions where their wording differs. FR-TSK-17 through FR-TSK-19 and DR-08 define canonical work, direct assignment, accountable delegation and migration. FR-UI-11 and FR-UI-12 define the reporting directory and dialer. FR-XV-03 through FR-XV-07 define receiving-leader decisions and explicitly escalated FCO intervention. The backend authorizes each decision and mutation. Deferred AI and deployment isolation follow their existing requirements.
