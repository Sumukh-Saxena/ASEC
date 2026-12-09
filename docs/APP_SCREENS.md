# App Screens & Controls

| Control | Endpoint | Role | Success result | Failure result | Double-tap behaviour |
|---|---|---|---|---|---|
| Home: My tasks | — (navigation) | Volunteer | Opens My tasks screen | — | Navigates once |
| Home: Open tasks | — (navigation) | Volunteer | Opens Open tasks screen | — | Navigates once |
| Home: Created tasks | — (navigation) | AH | Opens Created tasks screen | — | Navigates once |
| Home: Create task | — (navigation) | AH | Opens Create task screen | — | Navigates once |
| Home: Notifications | — (navigation) | Volunteer, AH, Head, Admin | Opens Notification inbox | — | Navigates once |
| Home: Sign out | `POST /auth/logout` | Volunteer, AH, Head, Admin | Clears session and returns to Sign in | Local session still cleared | Button disabled while in flight |
| Shared Error: Retry | Caller-provided reload | Any | Re-runs failed read | Shows error state again (hidden on `FORBIDDEN` / `UNAUTHENTICATED`) | Re-runs reload |
| Inbox: Pull to refresh | `GET /notifications` | Volunteer, AH, Head, Admin | Refreshes notification list and unread count | Shows error banner or error state | Refresh indicator active |
| Inbox: Notification row | `POST /notifications/{id}/read` | Volunteer, AH, Head, Admin | Marks item read, clears `Unread` badge, updates unread count | Shows error banner; preserves idempotency key for retry | Ignored while in flight; 1 request sent |
| Volunteer tasks: Pull to refresh | `GET /dashboard/volunteer` | Volunteer | Refreshes `tasks` or `open_tasks` list | Shows error state | Refresh indicator active |
| Volunteer tasks: Task row | — (navigation) | Volunteer | Opens Task detail for `taskId` | — | Navigates once |
| Task detail: Accept | `POST /tasks/{id}/agreement` (`ACCEPTED`) | Volunteer | Refetches task; enables Start | Shows error banner; `CONFLICT` refreshes task; reuses key on retry | Disabled while in flight; 1 request sent |
| Task detail: Deny (Confirm) | `POST /tasks/{id}/agreement` (`DENIED`) | Volunteer | Prompts confirmation first; on confirm refetches (or returns on 404) | Shows error banner; `CONFLICT` refreshes task; reuses key on retry | Disabled while in flight; 1 request sent |
| Task detail: Claim | `POST /tasks/{id}/claims` | Volunteer | Refetches task; enables Start | Shows error banner; `CONFLICT` refreshes task; reuses key on retry | Disabled while in flight; 1 request sent |
| Task detail: Start | `POST /tasks/{id}/status` (`IN_PROGRESS`) | Volunteer | Refetches task; enables Complete | Shows error banner; `CONFLICT` refreshes task; reuses key on retry | Disabled while in flight; 1 request sent |
| Task detail: Complete | `POST /tasks/{id}/status` (`COMPLETED`) | Volunteer | Refetches task; disables further status actions | Shows error banner; `CONFLICT` refreshes task; reuses key on retry | Disabled while in flight; 1 request sent |
| Create task: Submit | `POST /tasks` | AH | Validates locally, creates task, navigates to Created task detail | Shows validation or API error; reuses key on retry | Disabled while in flight; 1 request sent |
| Created tasks: Pull to refresh | `GET /dashboard/ah` | AH | Refreshes `created_tasks` list | Shows error state | Refresh indicator active |
| Created tasks: Task row | — (navigation) | AH | Opens Created task detail for `taskId` | — | Navigates once |
| Created task detail: Cancel (Confirm) | `POST /tasks/{id}/cancel` | AH | Prompts reason + confirmation; cancels task and returns | Shows error banner; reuses key on retry | Disabled while in flight; 1 request sent |
