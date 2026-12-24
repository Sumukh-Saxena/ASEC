# Push delivery: running the dedicated sender

`python -m backend deliver` is the process that sends pending notifications
through FCM. It is separate from `run-live` (polling), from `serve-api` (the
HTTP API) and from the app. It never writes proposals, tasks or message content;
it only drains `notification` rows through the attempt ledger.

Everything here is owner-run. No real service account, device token or FCM send
is required by the test suite; the tests use fakes. See `docs/KNOWN_GAPS.md` for
what has and has not been verified against the real service.

## What the process does

One tick:

1. recovers stale `SENDING` claims left by a crashed process (a live claim is protected by its `claimed_at` lease);
2. claims eligible `PENDING`/`FAILED` rows in one transaction and records `claimed_at`;
3. renders each notification from current domain state;
4. sends it through FCM with no transaction open;
5. writes the attempt and the new state (`SENT`, `FAILED`, `EXHAUSTED`) only while this worker still owns the claim.

A `SENDING` claim is leased: the row records when it was claimed and is not
recovered while the lease is live (`NOTIFICATION_CLAIM_LEASE_SECONDS`, default
300 seconds). Only after the lease expires does recovery return an ambiguous row
to `PENDING` with a `WORKER_CRASH_AFTER_SEND` attempt; an old worker whose lease
expired cannot overwrite the new claim. Delivery remains at-least-once because
the provider call happens outside the transaction, so keep the lease longer than
the provider call timeout.

`--once` runs exactly one tick and exits. Without `--once` the process waits
`WORKER_INTERVAL_SECONDS` after a success and retries failed ticks with the
worker backoff (`WORKER_BACKOFF_MIN_SECONDS` doubling to
`WORKER_BACKOFF_MAX_SECONDS`). Ctrl+C exits cleanly with status 0.

The process prints counts only:

```text
attempted=1 sent=1 retrying=0 exhausted=0
```

It never prints a token, a title, a body or provider prose.

## Prerequisites

- A migrated database. `deliver` never creates or migrates a database.
- The optional `push` extra installed from the pinned set.
- A Firebase service account for the **same Firebase project** as the app's
  `google-services.json`.
- One process only. See the lock section.

### Install the extra

```powershell
.venv\Scripts\python.exe -m pip install -c constraints-push.txt -e ".[push]"
```

Without the extra the core suite still runs; `deliver` refuses at preflight
with `PUSH_PROVIDER_NOT_CONFIGURED`.

### Service account

Keep the JSON file outside the repository. Load it into the environment without
printing or copying it into a prompt, log or issue:

```powershell
$env:FCM_SERVICE_ACCOUNT_JSON = Get-Content -Raw C:\asec-secrets\fcm-service-account.json
```

Never commit it, paste its contents, or echo the variable. If the file is
unreadable or invalid, `deliver` refuses with a fixed code and no account
content.

The app's `app/android/app/google-services.json` and this service account must
come from the same Firebase project. Compare the project privately; do not paste
either file into a chat.

## Database and API wiring

`serve-api` takes no `--db`. It reads the database from `ASEC_DB_PATH` and
requires an existing migrated file. Point both processes at the same file:

```powershell
$env:ASEC_DB_PATH = 'C:\asec\data\asec.db'
```

Then run the API and delivery processes separately:

```powershell
# Terminal 1: HTTP API (no migrations)
.venv\Scripts\python.exe -m backend serve-api

# Terminal 2: one delivery tick, then exit
.venv\Scripts\python.exe -m backend deliver --once

# Terminal 2: continuous delivery
.venv\Scripts\python.exe -m backend deliver
```

`--db <path>` overrides `ASEC_DB_PATH` for `deliver`. As a safety rule, a
`--db` that resolves to the configured `ASEC_DB_PATH` is refused; use the
environment variable when you intend to run against that path. The database must
already exist and have migrations applied; a missing file is a refusal, not a
new empty database.

## One process only

`deliver` takes an OS lock on the empty marker file:

```text
<resolved database path>.deliver.lock
```

A second `deliver` against the same database exits 2 with
`deliver is already running against this database`. The lock is released on
normal exit, Ctrl+C and process death; the marker file may remain and is safe to
leave in place. The claim lease prevents resetting a live `SENDING` row, but it
does not replace the lock: after a lease expires an ambiguous send can still be
retried. Do not run `deliver` and another delivery hook against the same
database at the same time.

## Pause switch

The Admin `DELIVERY` pause is honoured. While paused, each tick prints
`attempted=0 sent=0 retrying=0 exhausted=0` and leaves rows untouched. A pause
cannot interrupt an in-flight send; it stops the next tick.

## Startup refusals

The process exits 2 without touching a row when:

- the database file is missing (`apply migrations before deliver` is printed);
- `FCM_SERVICE_ACCOUNT_JSON` is missing (the key name is printed, never a value);
- the optional extra or signing is unusable
  (`PUSH_PROVIDER_NOT_CONFIGURED`);
- the delivery lock is held.

Preflight proves the extra imports, the account parses and one bearer token can
be signed. Signing contacts Google's OAuth endpoint, so a pass proves that
endpoint is reachable and that the key is accepted. It makes **no FCM request**,
so it still does not prove that the FCM API is enabled, that the project matches
the app, or that the device token is valid. Only a real send exercises those;
see `docs/KNOWN_GAPS.md`.

## Using a public HTTPS address

If you already have a public HTTPS address for the API (for example a Tailscale
funnel), skip the "Phone setup and local API" section below. Put that address in
`app/src/config.local.ts` as `API_BASE_URL`, then rebuild and install the app
(the app still needs its `google-services.json`, see `docs/PUSH_APP_SETUP.md`).
HTTPS needs no cleartext exception in the debug network security config. Do not
commit the address, and keep it out of chats and logs.

## Phone setup and local API

Use the same Firebase project for the app file and the service account.

1. Put the owner-supplied `google-services.json` in
   `app/android/app/`. It is git-ignored; never commit it.
2. `app/src/config.local.ts` is untracked and is created from the example by
   `npm run <script>`. Set the API base URL there.
3. Prefer `adb reverse` so the development API (including the dev OTP console)
   stays on the host loopback and is not exposed on the LAN:

   ```powershell
   adb reverse tcp:8000 tcp:8000
   ```

   In `app/src/config.local.ts`:

   ```ts
   export const API_BASE_URL = 'http://127.0.0.1:8000';
   ```

   The tracked debug file
   `app/android/app/src/debug/res/xml/network_security_config.xml` allows
   cleartext only for the single listed domain. Temporarily change that
   `<domain>` to `127.0.0.1` for this build.
4. Rebuild and reinstall:

   ```powershell
   cd app
   npm run build:android
   adb install -r android/app/build/outputs/apk/debug/app-debug.apk
   ```

   Or `npm run android` to build, install and start Metro.
5. Revert the tracked XML edit after the test; it must not be committed:

   ```powershell
   git restore -- app/android/app/src/debug/res/xml/network_security_config.xml
   ```

If you must use the LAN instead of `adb reverse`:

- start the API with `API_HOST=0.0.0.0` and
  `API_ALLOW_NON_LOOPBACK=true` (both are required opt-ins);
- set `API_BASE_URL` to the host's non-loopback LAN address in
  `app/src/config.local.ts`;
- temporarily put that same LAN address in the debug network security config;
- allow the port through the host firewall;
- rebuild, reinstall, and revert the tracked XML edit as above.

## End-to-end smoke test

An AH signs in, creates a task and runs one delivery tick. Run every step in the
same PowerShell session, with `ASEC_DB_PATH` set to the migrated database used
by `serve-api`, and with the phone already signed in and its push endpoint
registered. Replace the `<...>` placeholders. Never copy a real code or token
into a file, log, issue or chat.

```powershell
$api = 'http://127.0.0.1:8000'
$roll = '<AH_ROLL_NUMBER>'

# 1. Ask for a sign-in code; it arrives by Discord DM.
Invoke-RestMethod -Method Post -Uri "$api/auth/otp" `
  -ContentType 'application/json' `
  -Body (@{ roll_number = $roll } | ConvertTo-Json)

# 2. Exchange the code for a session token. The token stays in memory.
$session = Invoke-RestMethod -Method Post -Uri "$api/auth/verify" `
  -ContentType 'application/json' `
  -Body (@{ roll_number = $roll; code = '<CODE_FROM_THE_DM>' } | ConvertTo-Json)
$headers = @{ Authorization = "Bearer $($session.token)" }

# 3. Create a task (201). An OPEN task notifies the active Volunteers in the
#    source vertical, so the phone must be signed in as one of them. To target
#    any other person, use assignment_mode 'EXPLICIT' plus assignee_person_ids.
$verticalId = 1  # replace with the AH's real vertical id
$body = @{
    source_vertical_id = $verticalId
    assignment_mode    = 'OPEN'
    people_needed      = 1
    description        = 'Push delivery smoke test'
} | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "$api/tasks" `
  -Headers $headers -ContentType 'application/json' -Body $body

# 4. Send exactly one delivery tick against the same database.
.venv\Scripts\python.exe -m backend deliver --once
```

The phone receives the notification and the tick prints counts only (for
example `attempted=1 sent=1 retrying=0 exhausted=0`). Neither the session token
nor the sign-in code is printed.

## Troubleshooting

- **`PUSH_PROVIDER_NOT_CONFIGURED`**: install the `push` extra, check the JSON
  parses, and check the account can sign. No secret is printed.
- **`Required configuration 'FCM_SERVICE_ACCOUNT_JSON' ...`**: the variable is
  unset or empty in this terminal.
- **`deliver is already running`**: another process holds the lock. Stop it
  before starting a second one; the lock is not cleared by deleting the marker
  while that process is alive.
- **`database does not exist; apply migrations before deliver`**: run the
  migration step used for the API database first, and point both processes at
  the same file through `ASEC_DB_PATH`.
- **Notifications stay `PENDING`**: check the `DELIVERY` pause, then the attempt
  ledger. A missing active endpoint is recorded as `NO_ENDPOINT` and exhausted.
- **The app receives nothing but the inbox works**: confirm the app file and
  service account are the same project, notifications are permitted, and the
  device token was registered after the last sign-in. The inbox remains the
  guaranteed channel.

## API readiness and process heartbeats (S9)

`GET /healthz` remains a liveness response. `GET /readyz` is a public,
read-only readiness probe: it checks that the configured database is reachable
and fully migrated, then checks configured worker/delivery heartbeats. A ready
API returns `200 {"status":"ready"}`. A not-ready API returns `503` with only
fixed reason codes: `DATABASE_UNREACHABLE`, `SCHEMA_NOT_MIGRATED`,
`WORKER_HEARTBEAT_STALE`, and `DELIVERY_HEARTBEAT_STALE`. It never returns
database paths or diagnostic messages and never runs migrations.

`run-live` and `deliver` atomically replace `<database>.worker.heartbeat` and
`<database>.deliver.heartbeat` after successful ticks. Each file contains a
UTC completion timestamp and the actual tick interval in seconds, including a
`--interval-seconds` override. A worker tick with any failed group poll does
not refresh its heartbeat. Delivery tick exceptions do not refresh the file;
recorded per-notification failures are still completed delivery attempts and
do refresh it.

Readiness settings:

| Variable | Default | Meaning |
| --- | ---: | --- |
| `READYZ_HEARTBEAT_STALE_MULTIPLIER` | `3` | Stale after this multiple of the interval stored in that heartbeat |
| `READYZ_EXPECT_WORKER` | `false` | Set `true` if `run-live` should be monitored; a missing/stale/unreadable file then makes readiness fail |
| `READYZ_EXPECT_DELIVERY` | `false` | Set `true` if `deliver` should be monitored; a missing/stale/unreadable file then makes readiness fail |

The expected-process flags default off because some deployments may not run
one of these processes continuously. **A deployment must enable the flag for
each process it expects `/readyz` to monitor.** Point an external uptime checker
at the deployment's public HTTPS `/readyz` URL and alert when it does not return
200; a free checker can send email or phone notifications. The probe indicates
API/database/process readiness, not successful delivery of every notification
or health of every external service.
