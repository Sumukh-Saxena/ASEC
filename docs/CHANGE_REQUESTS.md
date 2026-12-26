# Owner-approved change requests CR1-CR4 (2026-12-13)

These four changes are the only approved exceptions to existing Admin/Head/AH/Volunteer
behaviour for the FC/FCO work. Requirement IDs are referenced, not changed: FR-AUT-04,
FR-XV-02..06, FR-TSK-03/05/08/11/16. `docs/SRS.md` was reconciled to the approved
FC/FCO scope on 22 Dec 2026 (see `docs/DECISIONS.md` §E); these CRs remain the
authoritative record of the behavioural exceptions.

## CR1 - Cross-vertical creation flow

Applies to the manual task-creation screen (`POST /tasks`) and the
proposal-review accept flow (`POST /proposals/{id}/accept`).

- A cross-vertical task (responsible vertical differs from source vertical) no
  longer offers the Explicit/Open assignment choice first, and no longer lists
  the creator's own volunteers.
- The creator selects the responsible vertical, then one or more active AHs of
  that vertical as EXPLICIT assignees.
- The server rejects a cross-vertical task that carries volunteer assignees, an
  OPEN/NONE mode, or an AH outside the responsible vertical. This is enforced in
  the service, not only in the app.
- Existing approval rules remain (FR-XV-03..06): an AH-authored cross-vertical
  task is PENDING with a request to every AH and Head of the responsible
  vertical; first decision wins; history is recorded. On approval the assigned
  AHs become AWAITING and are notified; on denial the task never goes live.
- Same-vertical creation is unchanged except for CR4.

## CR2 - Heads create cross-vertical tasks

- A Head may create a cross-vertical task assigned to AHs of the responsible
  vertical, under the same CR1 rules.
- FR-XV-02 is preserved: a Head-authored cross-vertical task goes live as soon
  as it is created/accepted; the Head of the responsible vertical and the
  assigned AHs are notified. There is no approval step.
- The Head UI offers this path. The route (`TASK_CREATE`) and service allow it
  for Heads only among existing roles; Volunteers remain refused and AH
  behaviour follows CR1.

## CR3 - My Team: view a subordinate's current tasks

- Tapping a person in My Team opens a read-only list of that person's current
  tasks: description, status, vertical, task state and assignment status.
  COMPLETED, CANCELLED and DENIED tasks/assignments are excluded.
- New endpoint: `GET /team/{person_id}/tasks`.
- Authorization reuses the existing team visibility rules: a Head may view AHs
  and volunteers exposed by the team view (AHs sharing a Head vertical, and
  volunteers reporting to those AHs); an AH may view their own direct volunteer
  reports. Nobody outside the viewer's scope is visible, and Volunteers, Admin,
  FR-UI-12 extends scoped task inspection to FC and FCO.
- The response is an explicit allow-list: no phone numbers, no source-message
  text, and no tasks from verticals outside the viewer's scope.

## CR4 - Heads create tasks for AHs

- A Head may create an internal task assigned to one or more active AHs of
  their own vertical (their subordinates), as an AH assigns to volunteers:
  EXPLICIT assignees with AWAITING agreement (FR-TSK-03/05), notifications and
  history. The creator may cancel/edit per FR-TSK-08/16.
- AH-to-Volunteer assignment is unchanged. Heads assigning directly to
  volunteers remains as it is today.

## Authorization-matrix diff against tag `pre-cr1`

Only the four FR-AUT-04 columns (Admin, Head, AH, Volunteer) are compared.

| Row | Column | pre-cr1 | after CR1-CR4 | Explanation |
| --- | --- | --- | --- | --- |
| _none_ | _none_ | _unchanged_ | _unchanged_ | No FR-AUT-04 cell changes. |

The new team task route is a non-matrix operation with explicit role sets
(Head, AH), like `TEAM_READ` and `TEAM_MEMBERS_READ`; the AH-list helper for
cross-vertical selection is also non-matrix (Head, AH). No existing matrix cell
is changed by CR1-CR4.

## Dec 2026 Owner-Approved Updates (2026-12-24, `docs/DECISIONS.md` §F)

The following owner-approved changes extend and supersede parts of the baseline
above (tracked as Slices 0–6):

- **OD-F-1**: Manager (`reports_to`) moves from `person` to `person_vertical`
  with `created_at`; My Team and announcements are scoped per vertical.
- **OD-F-2**: Google sign-in (Firebase Auth via `google-auth`) replaces Discord
  OTP; OTP endpoints are removed.
- **OD-F-3**: AHs add/remove their own volunteers per vertical using name and roll number only (phone nullable and collected from the volunteer later); phone uniqueness applies to active people only; Admin can fix/remove others via backend/CLI only (no Admin UI).
- **OD-F-4**: FCOs may create `INTERNAL` tasks (EXPLICIT to Heads/AHs/volunteers, or OPEN claimable by volunteers only) in any vertical; that vertical's Heads are notified but cannot edit, reassign, or cancel FCO-created tasks.
- **OD-F-5**: Optional Connect Discord OAuth2 linking (skippable with permanent warning) with confirmation step; `roster-correct` supports set and clear (CLI/backend only); notifications never fail without a Discord ID.
- **OD-F-6**: `/task` Discord slash command for AH, Head, and FCO reusing the task service and approval rules; options in order `description`, `assignees` (single comma-separated mention string, no app-level count limit), `people`, `vertical`.
- **OD-F-7**: Leave requests (FR-ROS-07) and volunteer phone onboarding `+91` default / phone display / Call dialer (FR-ROS-08, FR-UI-09..11).

The recovered owner decisions are reflected in FR-TSK-18, FR-TSK-19, FR-XV-07, FR-UI-12 and DR-08. These update earlier CR and FC/FCO behavior for accountable delegation, use of a single canonical task, task-first navigation and explicit escalation.
