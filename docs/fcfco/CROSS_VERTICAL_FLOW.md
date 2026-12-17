# Cross-vertical flow (hybrid model)

This document describes how the FC/FCO feature extends the existing
cross-vertical task and approval workflow. It summarizes behaviour implemented
against `docs/SRS.md` (FR-XV-02..06, FR-AUT-01/02/04/06, FR-NOT-01/04/05/07)
without changing the Admin → Heads → AHs → Volunteers reporting structure.

## Who creates what

| Creator | Task type | Goes live when | Who approves |
|---|---|---|---|
| Head | Internal vertical task | Immediately (existing behaviour) | Not required |
| Head | Cross-vertical task | Immediately: the task is visible and live for the responsible vertical | Not required; the responsible vertical acts on it |
| AH | Cross-vertical task | Only after approval | A Head or AH of the responsible vertical, or an FCO (first valid decision wins) |
| FC | Festival task | Immediately, assigned to one Head or FCO | Not required; this is the separate `festival_task` record, never a vertical task |

- FC and FCO are independent, organisation-wide roles with no manager and no
  vertical ownership. They do not become managers of Heads, AHs or Volunteers.
- FC may assign festival tasks to Heads and FCOs only. FC may never assign a
  vertical task, and may never approve, decline, decide, reassign or edit one.
- FCO may never assign any task, including to Heads. FCO authority is limited to
  festival tasks assigned to them, cross-vertical approvals/escalations, the
  organisation-wide directories and FCO read models (including read-only
  cross-vertical task detail at `GET /coordination/tasks/{task_id}`, with no
  volunteer names or sub-AH contacts).

## Approval order for an AH-created cross-vertical request

1. The request is stored as `approval_request` and the task stays hidden from
   the responsible vertical while `approval_state` is `PENDING`.
2. The responsible vertical's Head and AHs are the default recipients. The FCO
   roster is an additional organisation-wide eligible decider for pending
   cross-vertical requests only.
3. The first valid decision commits atomically. A later decision attempt is
   refused and changes nothing; the task becomes `APPROVED` or `DENIED`.
4. A denied request stays denied. Only an active FCO may **reopen and override**
   a denied cross-vertical request, and that override is audited as an explicit
   FCO exception: it records the decision actor, appends task history and
   notifies the requester and the responsible vertical. No other role can
   override a decision, and an FCO cannot override a pending or approved
   request.

## Head-created cross-vertical task and decline

A Head-created cross-vertical task is live immediately; there is no approval
request. Before any assignee accepts work, the Head of the responsible vertical
may decline it with a required reason:

- the task is cancelled with the normal cancellation semantics (unfinished
  assignees are cancelled, history is appended and assignees are notified);
- the creator is notified that the task was declined;
- an FCO escalation is raised (or an existing escalation for that task is
  annotated) so the exception is visible to coordination.

Once any assignee has accepted work, the receiving Head can no longer decline;
normal cancellation and completion rules apply. The source Head cannot decline
a task owned by another vertical.

## Visibility

- Seeing a task never implies permission to approve, reject, reassign or edit
  it. Authorisation is always enforced by the backend; hiding a UI control is
  not authorization.
- The responsible vertical sees live cross-vertical tasks and its own pending
  approvals. An AH sees the cross-vertical tasks they created. FCOs see the
  coordination read model and escalation inbox across verticals.
- FC sees only the high-level overview/monitoring surfaces, the Heads directory
  and festival tasks; FC has no vertical task or approval detail access.

## Escalation lifecycle

```
[ESCALATED_TO_FCO] ──▶ [RECEIVED] ──▶ [UNDER_REVIEW] ──▶ [COORDINATION_IN_PROGRESS] ──▶ [RESOLVED]
                                                                                          (requires note)
```

1. An involved Head or AH may escalate a pending cross-vertical approval
   request or a live, not-completed cross-vertical task. A title (1–120 chars)
   is required; description (up to 1000 chars) is optional.
2. One escalation exists per task or request. FCOs are notified (using the
   title) when it is raised; the raiser and coordination history are preserved.
3. FCOs move the escalation through `ESCALATED_TO_FCO` → `RECEIVED` →
   `UNDER_REVIEW` → `COORDINATION_IN_PROGRESS` → `RESOLVED`. Resolving without
   a prior coordination note requires a resolution note ("Resolve with note").
   Every transition and coordination note is append-only with actor and time.
4. A decline of a Head-created task reuses the same records: it creates the
   escalation when none exists, otherwise appends a coordination note without
   duplicating the FCO receipt.
5. Escalation records coordinate only. The task and approval tables remain the
   authority for task state and decisions; overriding a denied request is a
   separate audited approval decision, not an escalation status change.

## Progressive-disclosure team browsing

- **Heads** (`GET /team`): first open lists only directly assigned AHs. Tapping
  an AH opens that AH's tasks (`GET /team/{person_id}/tasks`); volunteer rosters
  (`GET /team/{person_id}/members`) load only on explicit tap of **View volunteers**.
  Neither the AH list nor the AH task response contains volunteer data.
- **AHs** (`GET /team`): unchanged; lists direct volunteer reports and their tasks.
- **FCOs**: see the Heads directory (`GET /festival/heads`) first, and look up a
  vertical's AH contacts (`GET /verticals/{vertical_id}/ah-contacts`) only on
  explicit tap. FCOs never see volunteer names or contacts below the AH tier.

## Stale pending requests

The FCO coordination tracking view reports each pending request's age. A
pending request older than `FCO_PENDING_STALE_SECONDS` (default 12 hours, see
`deploy/asec.env.example`) is marked `stale` at read time. The app shows a
"Stale" marker and lists stale requests first. Staleness is a coordination
signal, not a deadline, and never mutates the request or task.
