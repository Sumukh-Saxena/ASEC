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
