# Reporting line and direct-manager visibility

Status: implemented 2026-12-05. Authority: owner decision 2026-12-04 (recorded
for this slice; `docs/DECISIONS.md` and `docs/SRS.md` are not edited by this
change). Traceability: FR-ROS-01 (`reports-to` line is roster data), FR-AUT-01
(server-side authorization), FR-AUT-05 (current roster is read on every
request), FR-AUT-06 (denials are recorded), NFR-SEC-01 (authentication),
NFR-SEC-03 (visibility, with the proposed exception (d) below).

## 1. What the feature is

Every roster person may read the single person their `reports_to` column names.
The route is role-agnostic: a Volunteer sees the AH above them, an AH sees the
Head above them, and a person with no `reports_to` edge gets no manager. Only
the immediate manager is exposed; the manager's own manager is never followed.

The manager is returned only while that person's `active` flag is `1`. A
deactivated manager produces the same body as no manager at all, so the app
never displays an inactive contact.

## 2. API

`GET /me/manager`, authenticated, operation `ME_MANAGER` (a non-matrix route
operation: the FR-AUT-04 table is unchanged at 12 rows and 48 cells).

| Case | Response |
|---|---|
| manager exists and is active | `200 {"manager": {"id", "name", "role", "vertical_ids", "phone"}}` |
| no `reports_to` edge | `200 {"manager": null}` |
| manager row deactivated | `200 {"manager": null}` |
| no session | `401 UNAUTHENTICATED` |

The payload is built by `backend/api/serializers.py::visible_person_payload`
from `backend/visibility.py::visible_fields`; no handler decides visibility on
its own.

## 3. Visibility exception (d)

`backend/visibility.py` defines `MANAGER_CONTACT_VISIBLE = True` and returns
`ALL_FIELDS` when the target is the caller's direct manager. This is exception
(d) of NFR-SEC-03:

> (d) a person sees the contact details of their direct manager (the roster's
> `reports-to` edge), because that is the person they must be able to reach.

The hierarchy predicate `can_view_person` is deliberately unchanged. An AH
still cannot see the Head above them through the hierarchy, and exception (d)
does not extend to the manager's manager. Existing payload shapes (`/me`, the
dashboards, task assignees, approvals) are unchanged; only the new route emits
a manager.

## 4. Files

| File | Change |
|---|---|
| `backend/visibility.py` | exception (d), `MANAGER_CONTACT_VISIBLE`, `direct_manager` |
| `backend/api/handlers.py` | `GET /me/manager`, active-manager check |
| `backend/api/matrix.py` | `ME_MANAGER`, `NON_MATRIX_ROUTE_OPERATIONS`, route row |
| `tests/test_api_manager.py` | route and visibility tests |
| `tests/test_api_visibility.py` | AH-to-Head expectation updated for (d) |
| `tests/test_api_routes.py` | exact route table gains `/me/manager` |
| `docs/api/openapi.json` | regenerated |

## 5. Explicit non-goals

* No manager-of-manager chain, no org chart endpoint.
* No new role strings, roles or matrix cells.
* No edit to `docs/SRS.md` or `docs/DECISIONS.md`; the SRS amendment above is
  reported as a proposal in the session report.
* No task, proposal, message or notification content in the manager payload.
