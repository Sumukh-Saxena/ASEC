# App Screens & Controls

| Control | Endpoint | Role | Success result | Failure result | Double-tap behaviour |
|---|---|---|---|---|---|
| Home: My tasks | — (navigation) | Volunteer | Opens My tasks screen | — | Navigates once |
| Home: Open tasks | — (navigation) | Volunteer | Opens Open tasks screen | — | Navigates once |
| Home: Created tasks | — (navigation) | AH | Opens Created tasks screen | — | Navigates once |
| Home: Create task | — (navigation) | AH | Opens Create task screen | — | Navigates once |
| Home: Approvals | — (navigation) | AH, Head | Opens approval queue; unread approval count is shown when available | Queue loads its error/empty state | Navigates once |
| Home: Vertical overview | — (navigation) | Head | Opens Head dashboard task and cross-vertical overview | Shows retry/error state | Navigates once |
| Home: Notifications | — (navigation) | Volunteer, AH, Head, Admin | Opens Notification inbox | — | Navigates once |
| Home: Sign out | `POST /auth/logout` | Volunteer, AH, Head, Admin | Clears session and returns to Sign in | Local session still cleared | Button disabled while in flight |
| Shared Error: Retry | Caller-provided reload | Any | Re-runs failed read | Shows error state again (hidden on `FORBIDDEN` / `UNAUTHENTICATED`) | Re-runs reload |
| Inbox: Pull to refresh | `GET /notifications` | Volunteer, AH, Head, Admin | Refreshes notification list and unread count | Shows error banner or error state | Refresh indicator active |
| Inbox: All / Unread filter | `GET /notifications?unread_only={false,true}` | Volunteer, AH, Head, Admin | Loads selected notification view | Preserves current rows and shows read error state | Latest filter request wins (`s5InboxAndListLimits.test.tsx`) |
| Inbox: Notification row | `POST /notifications/{id}/read` | Volunteer, AH, Head, Admin | Marks item read, clears `Unread` badge, updates unread count | Shows error banner; preserves idempotency key for retry | Ignored while in flight; 1 request sent |
| Inbox: Mark read in Unread view | `POST /notifications/{id}/read` | Volunteer, AH, Head, Admin | Row stays until next refresh, then filtered result updates | Keeps row visible and shows error (`s5InboxAndListLimits.test.tsx`) | No list jump; one mutation |
| Volunteer tasks: Pull to refresh | `GET /dashboard/volunteer` | Volunteer | Refreshes `tasks` or `open_tasks` list | Shows error state | Refresh indicator active |
| My tasks: First-50 note | `GET /dashboard/volunteer` (`has_more.tasks`) | Volunteer | Shows “Showing the first 50. More are not shown in this version.” when more exist | No note when `has_more` is false (`s5InboxAndListLimits.test.tsx`) | Informational only |
| Open tasks: First-50 note | `GET /dashboard/volunteer` (`has_more.open_tasks`) | Volunteer | Shows “Showing the first 50. More are not shown in this version.” when more exist | No note when `has_more` is false (`s5InboxAndListLimits.test.tsx`) | Informational only |
| Volunteer tasks: Task row | — (navigation) | Volunteer | Opens Task detail for `taskId` | — | Navigates once |
| Task detail: Accept | `POST /tasks/{id}/agreement` (`ACCEPTED`) | Volunteer | Refetches task; enables Start | Shows error banner; `CONFLICT` refreshes task; reuses key on retry | Disabled while in flight; 1 request sent |
| Task detail: Deny (Confirm) | `POST /tasks/{id}/agreement` (`DENIED`) | Volunteer | Prompts confirmation first; on confirm refetches (or returns on 404) | Shows error banner; `CONFLICT` refreshes task; reuses key on retry | Disabled while in flight; 1 request sent |
| Task detail: Claim | `POST /tasks/{id}/claims` | Volunteer | Refetches task; enables Start | Shows error banner; `CONFLICT` refreshes task; reuses key on retry | Disabled while in flight; 1 request sent |
| Task detail: Start | `POST /tasks/{id}/status` (`IN_PROGRESS`) | Volunteer | Refetches task; enables Complete | Shows error banner; `CONFLICT` refreshes task; reuses key on retry | Disabled while in flight; 1 request sent |
| Task detail: Complete | `POST /tasks/{id}/status` (`COMPLETED`) | Volunteer | Refetches task; disables further status actions | Shows error banner; `CONFLICT` refreshes task; reuses key on retry | Disabled while in flight; 1 request sent |
| Create task: Submit | `POST /tasks` | AH | Validates locally, creates task, navigates to Created task detail | Shows validation or API error; reuses key on retry | Disabled while in flight; 1 request sent |
| Create task: Task type | — (local selection) | AH | Selects same-vertical or cross-vertical task | Requires a distinct responsible vertical for cross-vertical work | Selection updates form once |
| Create task: Responsible vertical | `GET /verticals` | AH | Chooses the other vertical for a cross-vertical request | Shows load/error state; excludes source vertical | Selection updates form once |
| Create task: Sent for approval | `POST /tasks` | AH | Shows “Sent for approval” when backend returns `PENDING`; remains on form | Shows API error | One request per submit |
| Approvals: Queue row | `GET /approvals` | AH, Head | Opens the selected approval detail | Shows empty/error state | Navigates once |
| Approval detail: Approve | `POST /approvals/{id}/decision` | AH, Head | Saves decision, refreshes request and hides decision controls | Shows API error; preserves key on retry | Disabled while in flight; 1 request sent |
| Approval detail: Deny | — (confirmation) | AH, Head | Asks for confirmation before submitting | Keeps request unchanged until confirmed | Confirmation opens once |
| Approval detail: Confirm deny | `POST /approvals/{id}/decision` | AH, Head | Saves denial and optional message, refreshes request and hides decision controls | Shows API error; preserves key on retry | Disabled while in flight; 1 request sent |
| Approval detail: Optional message | — (local input) | AH, Head | Adds a note to the decision | — | — |
| Head overview: Task row | `GET /dashboard/head` | Head | Opens task detail for that vertical | Shows retry/error state | Navigates once |
| Head overview: Cross-vertical task | `GET /dashboard/head` | Head | Shows source/responsible verticals and opens task detail | Shows retry/error state | Navigates once |
| Created tasks: Pull to refresh | `GET /dashboard/ah` | AH | Refreshes `created_tasks` list | Shows error state | Refresh indicator active |
| Created tasks: First-50 note | `GET /dashboard/ah` (`has_more.created_tasks`) | AH | Shows “Showing the first 50. More are not shown in this version.” when more exist | No note when `has_more` is false (`s5InboxAndListLimits.test.tsx`) | Informational only |
| Created tasks: Task row | — (navigation) | AH | Opens Created task detail for `taskId` | — | Navigates once |
| Created task detail: Cancel (Confirm) | `POST /tasks/{id}/cancel` | AH | Prompts reason + confirmation; cancels task and returns | Shows error banner; reuses key on retry | Disabled while in flight; 1 request sent |
| Created task detail: Edit task | — (opens form) | AH creator, Head of responsible vertical, Admin | Shows description, plus people needed for open tasks | — | Form opens once |
| Edit task: Description | — (local input) | AH creator, Head, Admin | Records the new description | — | — |
| Edit task: People needed | — (local input) | AH creator, Head, Admin | Records the new count for open tasks | — | — |
| Edit task: Save | `PATCH /tasks/{id}` | AH creator, Head, Admin | Saves changed fields with the loaded version, closes the form and shows the new values | Shows error banner; `CONFLICT` shows the stale-edit message with Reload / Apply again; reuses key on retry | Disabled while in flight; 1 request sent |
| Edit task: Discard | — (confirmation) | AH creator, Head, Admin | Closes the form when nothing changed; otherwise asks first | — | — |
| Edit task: Discard (Confirm) | — (local) | AH creator, Head, Admin | Drops the edits and closes the form | — | — |
| Edit task: Reload | `GET /tasks/{id}` | AH creator, Head, Admin | Replaces the draft with the server version and clears the stale-edit message | Shows error banner | Disabled while in flight; 1 request sent |
| Edit task: Apply my changes again | `GET /tasks/{id}` then `PATCH /tasks/{id}` | AH creator, Head, Admin | Re-reads the version and retries the draft with a new idempotency key | Shows error banner; `CONFLICT` shows the stale-edit message again | Disabled while in flight; 1 request sent |
| Created task detail: Reassign | `GET /dashboard/ah` or `GET /dashboard/head` | AH creator, Head of responsible vertical, Admin | Shows current assignees and role-scoped volunteer choices (Head uses `people`; AH/Admin use `volunteers`) | Shows load/error state | Form opens once |
| Reassign: Person to replace | — (local selection) | AH creator, Head of responsible vertical, Admin | Marks one assignee for removal | — | — |
| Reassign: Replacement volunteer | — (local selection) | AH creator, Head of responsible vertical, Admin | Marks one volunteer to add; Admin receives the AH dashboard `volunteers` list, empty when Admin has no direct-report volunteers | — | — |
| Reassign: Confirm | `POST /tasks/{id}/reassign` | AH creator, Head of responsible vertical, Admin | Sends one `remove` and one `add`, then refreshes the detail | Shows error banner; reuses key on retry | Disabled while in flight; 1 request sent |
| Home: Settings | Navigation | Volunteer, AH, Head, Admin | Opens Settings | Navigation remains available | Navigates once (`s5SignInAndSettings.test.tsx`) |
| Sign in: Resend code | `POST /auth/otp` | Signed out | Shows neutral guidance and starts visible 30-second cooldown | Same neutral guidance for `RATE_LIMITED`; other failures show safe request error (`s5SignInAndSettings.test.tsx`) | Disabled during cooldown; test enables after 30 seconds |
| Sign in: Use a different roll number | Local navigation | Signed out | Returns to roll number entry | Keeps sign-in flow usable (`s5SignInAndSettings.test.tsx`) | Changes entry step once |
| Settings: Manager | `GET /me/manager` | Volunteer, AH, Head, Admin | Shows manager name or “No manager listed” | Error and retry stay within Settings (`s5SignInAndSettings.test.tsx`) | One request; retry on demand |
| Settings: Open system settings | `Linking.openSettings` | Volunteer, AH, Head, Admin | Opens device settings | Shows a local error if unavailable (`s5SignInAndSettings.test.tsx`) | One open request per tap |
| Settings: Sign out | `POST /auth/logout` | Volunteer, AH, Head, Admin | Clears session and returns to Sign in | Local session still cleared | Button disabled while in flight (`s5SignInAndSettings.test.tsx`) |
| Settings: Name, role and verticals | `GET /me` | Volunteer, AH, Head, Admin | Shows the signed-in profile (`s5SignInAndSettings.test.tsx`) | Uses available profile values | Read only |
| Settings: Push status | Local push state | Volunteer, AH, Head, Admin | Shows current notification registration status (`s5SignInAndSettings.test.tsx`) | Shows unavailable status without breaking Settings | Read only |
| Settings: App version | `package.json` build metadata | Volunteer, AH, Head, Admin | Shows the configured app version (`s5SignInAndSettings.test.tsx`) | Build metadata remains authoritative | Read only |
| Privacy consent: Notice text | `GET /privacy-notice` | Signed-in session with a newer or missing acceptance | Displays the exact current notice text returned by the backend (`s7PrivacyConsentScreen.test.tsx`) | Consent check or notice fetch failure blocks app entry and offers Retry / Sign out | Read only; no client copy |
| Privacy consent: I agree and continue | `POST /me/consent` | Signed-in session requiring current consent | Records acceptance for the displayed notice version, then enters the app (`s7ConsentGate.test.ts`) | API failure blocks app entry and offers Retry / Sign out | One submit while busy |
| Privacy consent: Retry | `GET /me/consent`, then `GET /privacy-notice` as needed | Consent check or acceptance failed | Rechecks backend state before app entry (`s7ConsentGate.test.ts`, `s7PrivacyConsentScreen.test.tsx`) | Remains blocked on another failure | One retry while busy |
| Privacy consent: Sign out | `POST /auth/logout` plus local session clear | Consent required or consent check failed | Clears the session and returns to sign-in (`s7ConsentGate.test.ts`, `s7PrivacyConsentScreen.test.tsx`) | Local sign-out completes if the request fails | One action while idle |
| Home: Team | `GET /team` (navigation) | AH, Head | Opens My team (`TeamScreen`) | Shows retry/error state | Navigates once |
| Home: Festival overview | `GET /festival/overview` (navigation) | FC, FCO | Opens organisation-wide vertical progress | Shows retry/error state | Navigates once |
| Home: Festival Heads | `GET /festival/heads` (navigation) | FC, FCO | Opens active Heads directory | Shows retry/error state | Navigates once |
| Home: AH contacts | `GET /verticals/{id}/ah-contacts` (navigation) | FCO | Opens vertical selector for AH contacts | Shows retry/error state | Navigates once |
| Home: Announcements | `GET /festival-announcements/feed` (navigation) | Volunteer, AH, Head, Admin, FC, FCO | Opens audience feed; FC/FCO also see Compose / Sent entry points | Shows retry/error state | Navigates once |
| Home: Festival tasks | `GET /festival-tasks/assigned-by-me` (navigation) | FC | Opens tasks assigned by the FC | Shows retry/error state | Navigates once |
| Home: Tasks from FC | `GET /festival-tasks/assigned-to-me` (navigation) | Head, FCO | Opens festival tasks received from FC | Shows retry/error state | Navigates once |
| Home: Coordination | `GET /coordination/tracking` (navigation) | FCO | Opens unified coordination tracking list | Shows retry/error state | Navigates once |
| Home: Escalations | `GET /coordination/escalations` (navigation) | FCO | Opens escalation inbox; unresolved count is shown when available | Shows retry/error state | Navigates once |
| Home: Admin dashboard | `GET /admin/dashboard` (navigation) | Admin | Opens read-only operations counts and switch states | Shows retry/error state | Navigates once |
| Team: Member row | `GET /team/{person_id}/tasks` (navigation) | AH, Head | Opens that person's current tasks (no contacts) | Shows retry/error state | Navigates once |
| Team: View volunteers | `GET /team/{ah_person_id}/members` | Head | Shows active volunteers reporting to the selected AH | Shows retry/error state | One request while loading |
| Team: All AHs / Back | `GET /team` | Head | Returns to the AH list | Shows retry/error state | Navigates once |
| Festival: Overview | `GET /festival/overview` | FC, FCO | Shows aggregate vertical progress and responsible Head without task or volunteer detail | Shows error state | Read only |
| Festival: Heads directory | `GET /festival/heads` | FC, FCO | Shows active Heads and contact numbers | Shows error state | Read only |
| Festival: Head AH contacts | `GET /verticals/{id}/ah-contacts` | FCO | Fetches AH contacts for a selected vertical only on explicit tap | Shows retry/error state | One request per vertical selection |
| Festival: Feed / Sent | `GET /festival-announcements/feed` or `/sent` | Feed: any signed-in role; Sent: FC, FCO | Loads the audience feed or private sent list | Shows retry/error state | Read only |
| Festival: Publish announcement | `POST /festival-announcements` | FC, FCO | Publishes to selected verticals or all verticals, clears the form and refreshes the sent view | Shows API error; preserves the idempotency key for retry of the same content and audience | Disabled while in flight; one request per publish |
| Festival: Assign task | `POST /festival-tasks` | FC | Creates a festival task for one active Head or FCO | Shows validation or API error; preserves the idempotency key for the same payload | Disabled while in flight; one request per submit |
| Festival: Cancel assigned task | `POST /festival-tasks/{id}/cancel` | FC | Cancels the unfinished task and reloads the list/detail | Shows API error; preserves the idempotency key for the same cancel | Disabled while in flight; one request per cancel |
| Festival: Advance received task | `POST /festival-tasks/{id}/status` | Head, FCO | Advances `NOT_STARTED` → `IN_PROGRESS` → `COMPLETED` and reloads | Shows API error; preserves the idempotency key for the same transition | Disabled while in flight; one request per transition |
| Festival: Task row / Back | `GET /festival-tasks/assigned-by-me` or `/assigned-to-me` (navigation) | FC, Head, FCO | Opens or closes the task detail without reassignment or editing controls | Shows retry/error state | Navigates once |
| Coordination: Nudge | `POST /coordination/nudges` | FCO | Sends one explicit nudge and shows notified/skipped counts | Shows API error; preserves the idempotency key for retry of the same item | Disabled while in flight; one request per tap |
| Coordination: Override denial (Confirm) | `POST /approvals/{id}/override` | FCO | Confirms the override, approves the request and reloads tracking | Shows API error; preserves the idempotency key for retry of the same decision/note | Disabled while in flight; one request per confirmation |
| Coordination: View task | `GET /coordination/tasks/{id}` (navigation) | FCO | Opens read-only cross-vertical task detail with aggregate counts only | Shows retry/error state | Navigates once |
| Escalations: Inbox row | `GET /coordination/escalations` (navigation) | FCO | Opens escalation detail | Shows retry/error state | Navigates once |
| Escalation detail: Advance | `POST /coordination/escalations/{id}/status` | FCO | Advances to the next status; resolving requires a note when none was recorded yet | Shows API error; preserves the idempotency key for the same status/note | Disabled while in flight; one request per transition |
| Escalation detail: Record action | `POST /coordination/escalations/{id}/actions` | FCO | Appends a coordination note and reloads the timeline | Shows API error; preserves the idempotency key for the same note | Disabled while in flight; one request per note |
| Escalation detail: Nudge / Override | `POST /coordination/nudges`, `POST /approvals/{id}/override` | FCO | Sends one nudge or confirms an override with the same single-flight idempotency behaviour as Coordination | Shows API error; preserves the key on retry | Disabled while in flight; one request while pending |
| Escalation panel: Escalate to FCO | `POST /coordination/escalations` | Involved AH/Head on a live cross-vertical task or pending request | Submits title + optional description, shows status, and refreshes the parent screen | Shows validation/API error; preserves the idempotency key on retry; `CONFLICT` refreshes the parent | Submit disabled while in flight; one request per submit |
| Task detail: Decline task | `POST /tasks/{id}/decline` | Head of the responsible vertical (live Head-created cross-vertical task) | Confirms reason and escalates/declines the task | Shows API error; preserves the idempotency key on retry; `CONFLICT` reloads the task | Disabled while in flight; one request per confirmation |
| FCO approval detail: Nudge | `POST /coordination/nudges` | FCO | Sends one nudge for the pending approval and shows notified/skipped counts | Shows API error; preserves the idempotency key on retry | Disabled while in flight; one request per tap |
| Admin dashboard: Metrics | `GET /admin/dashboard` | Admin | Shows read-only messages, buckets, relevance, tasks, notifications and switch states | Shows retry/error state | Read only; no pause/resume or export controls |
