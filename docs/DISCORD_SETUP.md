# Discord setup and live operation

> **Superseded authentication note (OD-F-2, OD-F-0):** Sign-in now uses **Google
> sign-in (Firebase Auth)**, not Discord OTP DMs. The OTP endpoints have been
> removed. Discord linking is optional (via OAuth2 `/auth/discord/start`) and
> the `run-live` polling worker is dormant in the default deployment.

This is the operator runbook for the historical Discord polling and OTP DM path.
The frontend never talks to Discord.

Everything here is owner-run. The test suite makes no real Discord call; it
uses stdlib loopback servers (`tests/discord_fake.py`). See
`docs/KNOWN_GAPS.md` for what has and has not been verified against the real
service.

## What the path does

1. `run-live` polls every mapped `source_group` channel with `GET
   /channels/{id}/messages`, page by page, and commits each message through
   `backend.ingest`.
2. Buckets form from the stored messages; the optional AI stages classify and
   propose. AI output never creates a task: a human reviews a proposal.
3. The OTP sender opens a DM with the sign-in person's roster Discord id and
   posts the one-time code there. The code exists only in the request body.
4. The same process runs a read-only health pass and raises alerts through the
   log.

Ingestion is never stopped by a pause switch; see the pause section.

## Prerequisites

- A migrated database (`python -m backend migrate`).
- A roster loaded with each person's `discord_user_id` (`roster-load`). An
  author whose id is not on the roster is still stored, but flagged
  `flag_unknown_sender` and never proposal-eligible.
- Mapped channels: at least one `source_group` row whose
  `discord_channel_id` is the channel the bot will read (`import-groups`).
- A Discord bot token loaded into the environment. Never commit it, echo it,
  or paste it into a chat, issue or prompt.

### Discord application

1. Create an application and a bot user in the Discord developer portal.
2. Enable the **Message Content** intent for the bot. Without it Discord
   returns messages with empty `content`; the smoke check reports that.
   No other privileged intent is needed (no members intent, no voice).
3. Invite the bot to the event server with the minimum permissions:
   - **View Channel** and **Read Message History** on every mapped channel;
   - **Send Messages** and, for DM delivery, the ability to DM the roster
     accounts (the account must share a guild with the bot; a closed DM fails
     with HTTP 403 and is recorded, never raised).
4. Copy only the channel ids into the group import file. Discord ids stay in
   the database and in the environment, never in a log, an alert or a report.

### Environment

| Variable | Default | Meaning |
|---|---|---|
| `DISCORD_BOT_TOKEN` | (required) | Bot token. Required by `discord-smoke`, `run-live` and the OTP DM sender. |
| `DISCORD_PAGE_LIMIT` | `100` | Messages per REST page (1-100). |
| `DISCORD_MAX_PAGES` | `10` | Pages fetched per poll before the next tick continues. |
| `DISCORD_TIMEOUT_SECONDS` | `10.0` | Per-request timeout. |
| `DISCORD_MAX_ATTEMPTS` | `4` | Attempts for one request (429 and 5xx are retried with backoff). |
| `DISCORD_BACKOFF_BASE_SECONDS` | `1.0` | First retry delay; doubles. |
| `DISCORD_BACKOFF_MAX_SECONDS` | `30.0` | Retry delay cap. |
| `DISCORD_POLL_INTERVAL_SECONDS` | `2.0` | Validated, but the live loop's pace comes from `WORKER_INTERVAL_SECONDS` / `--interval-seconds` (see below); this value is not consumed yet. |
| `DISCORD_ALLOWED_BOT_USER_IDS` | (empty) | Comma-separated bot ids whose messages are ingested. Any other bot or webhook author is skipped and counted. |
| `WORKER_INTERVAL_SECONDS` | `2.0` | Pace of the `run-live` loop between successful ticks. |
| `WORKER_BACKOFF_MIN_SECONDS` / `WORKER_BACKOFF_MAX_SECONDS` | `1.0` / `60.0` | Exponential backoff after a failed tick. |
| `ASEC_DB_PATH` | (none) | Production database path. `run-live` without `--db` reads this. |
| `AUTH_OTP_TTL_SECONDS` | `300` | OTP validity; also the DM sender's total rate-limit wait budget. |

Alert variables are listed in the health section below.

## The readiness checklist: `discord-smoke`

```powershell
.venv\Scripts\python.exe -m backend discord-smoke --channel-id <channel id>
```

It reads one recent page from the channel and stores it in a scratch database
(in memory by default, or `--db <path>`; it refuses the configured production
database path). It prints one row per check and a summary; no token, channel
id, guild id, user id or message text is printed.

```text
discord-smoke: 5 passed, 0 failed, 0 skipped
  token             PASS  accepted
  guild-membership  PASS  1 guild(s)
  channel-read      PASS  fetched=...
  message-content   PASS  n/m message(s) carried content
  ingest            PASS  stored=... duplicates=...
```

| Row | Question | Typical failure |
|---|---|---|
| `token` | Is the token accepted (`GET /users/@me`)? | `HTTP 401`: wrong/revoked token. Stops the run: everything else is `SKIP`. |
| `guild-membership` | Is the bot in at least one guild (`GET /users/@me/guilds`)? | `the bot is in no guild`: invite it. |
| `channel-read` | Can the bot read this channel? | `HTTP 403`: missing View Channel or Read Message History, or a wrong channel id. `HTTP 404`: not that channel. |
| `message-content` | Do messages carry text? | `every message had empty content`: the **Message Content** intent is disabled. An empty channel is a `SKIP`, never a pass. |
| `ingest` | Does the page store with its evidence? | `database error` or `malformed payload`. |
| `dm-self` (optional) | Can the bot open a DM? | `HTTP 403`: the account's DMs are closed or it shares no guild. |

Exit status is `0` when nothing failed, `2` when any check failed or the usage
is wrong.

The DM probe is opt-in and never sends a message: it only opens the DM
channel. Pass your own id and acknowledge ownership:

```powershell
.venv\Scripts\python.exe -m backend discord-smoke --channel-id <id> --dm-self <your id> --i-own-this-account
```

## Running the live path

```powershell
.venv\Scripts\python.exe -m backend run-live --once
.venv\Scripts\python.exe -m backend run-live --db <database path> --interval-seconds 2
```

- `--once` runs one poll-and-tick cycle and exits; use it for a first check
  after the smoke test.
- Without `--once` the process loops: a successful tick waits
  `WORKER_INTERVAL_SECONDS` (or `--interval-seconds`), a failed tick backs off
  exponentially between `WORKER_BACKOFF_MIN_SECONDS` and
  `WORKER_BACKOFF_MAX_SECONDS`.
- Run exactly one `run-live` process per database. Run the OTP sender inside
  the API process (`serve-api`, which loads `DISCORD_BOT_TOKEN`) and exactly one
  `deliver` process, as described in `docs/PUSH_DELIVERY.md`.
- Each cycle prints counts only, for example:

  ```text
  fetched=... stored=... duplicates=... failed=... skipped_replay=... assigned=...
  ```

A group whose poll or ingest fails gets no poll instant, so its clock is not
advanced and no bucket of that group closes; the remaining groups continue.

## Health and alerts

The health pass runs after each `run-live` tick, before delivery, and never
fails the tick. It reads counts and instants only: no content, no phone, no
Discord id. Conditions are logged through `asec.alerts` at `WARNING` (see
`LOG_FILE`), one line per rule:

```text
alert rule=... severity=... observed=... threshold=... at=... message=...
```

| Rule | Severity | Fires when |
|---|---|---|
| `OLDEST_BUCKET` | `CRITICAL` | The oldest unprocessed bucket is at least `ALERT_OLDEST_BUCKET_SECONDS` old. The worker is behind or stuck. |
| `UNKNOWN_SENDER` | `WARNING` | Unknown senders in the health window reach `ALERT_UNKNOWN_SENDER_COUNT`. |
| `UNMAPPED` | `WARNING` | Messages from an unmapped channel reach `ALERT_UNMAPPED_COUNT`. |
| `SILENT_GROUP` | `WARNING` | A mapped group has no message for `ALERT_SILENT_GROUP_MINUTES` during event hours (wrong channel, missing permission or a disabled intent). |
| `DELIVERY_FAILURE` | `WARNING` | Failed notification attempts in the window reach `ALERT_DELIVERY_FAILURE_COUNT`. |

| Variable | Default |
|---|---|
| `ALERT_HEALTH_WINDOW_MINUTES` | `15` |
| `ALERT_OLDEST_BUCKET_SECONDS` | `900` |
| `ALERT_UNKNOWN_SENDER_COUNT` | `10` |
| `ALERT_UNMAPPED_COUNT` | `10` |
| `ALERT_SILENT_GROUP_MINUTES` | `30` |
| `ALERT_DELIVERY_FAILURE_COUNT` | `10` |
| `ALERT_EVENT_HOURS_START` | `08:00` |
| `ALERT_EVENT_HOURS_END` | `23:00` |
| `ALERT_TIME_ZONE` | `Asia/Kolkata` |

Event hours are local to `ALERT_TIME_ZONE`; a window whose start is after its
end spans midnight. All thresholds are operator settings, not SRS values.

A condition is reported once and suppressed until it clears, so a long outage
does not flood the log. The worker also raises `POLL_FAILURE` after
`POLL_ALERT_AFTER_FAILURES` consecutive failed polls of one group.

### OTP delivery visibility

A failed DM is recorded as a sanitised outcome class in the private sign-in
ledger (`auth_attempt`, `kind = 'OTP_DELIVERY'`): `SENT`, `DM_CLOSED`,
`USER_NOT_FOUND`, `RATE_LIMITED`, `BOT_AUTH_FAILED`, `TRANSPORT_ERROR` or
`HTTP_<n>`. The code, the token and the Discord id are never recorded there.

Admin views:

- `GET /admin/otp-deliveries` lists the newest outcomes with the matched
  roster person, never the code.
- `GET /admin/dashboard` carries `messages.unknown_sender_last_24h` and
  `otp.failed_last_24h`.

A 429 is retried at most twice, and only when the wait fits inside the OTP's
remaining validity (`AUTH_OTP_TTL_SECONDS`); otherwise the send is recorded as
`RATE_LIMITED` without sleeping.

## Pause and resume

Both switches are Admin-only API operations (`GET /admin/system` reads them):

```text
POST /admin/system/pause   {"control": "PROCESSING"}
POST /admin/system/resume  {"control": "PROCESSING"}
POST /admin/system/pause   {"control": "DELIVERY"}
POST /admin/system/resume  {"control": "DELIVERY"}
```

- `PROCESSING` stops the worker's next pipeline tick (bucketing, relevance,
  proposals). Polling and ingestion continue.
- `DELIVERY` stops the next delivery tick; `deliver` prints zero counts while
  paused.
- Both are cooperative: neither interrupts an in-flight model or sender call,
  and neither is a host-level stop.

## Known limits

- Message edits, deletions and attachments are Post-MVP and are not handled;
  a stored message is not updated or removed later.
- Reactions are not polled; only reactions embedded in the delivered message
  payload are stored as evidence.
- There is no startup clock-skew check yet (plan §4.6.3); compare the host clock
  with a trusted source before going live.
- Discord DM sending and the live loop have not been exercised against the
  real Discord service yet. The smoke checklist is the first real call.
- Time-zone handling uses a fixed-offset fallback for `Asia/Kolkata`,
  `Asia/Calcutta` and UTC when the machine has no tz database.

## Troubleshooting

| Symptom | Likely cause | Action |
|---|---|---|
| `token FAIL HTTP 401` | Token wrong, revoked or from another application. | Replace `DISCORD_BOT_TOKEN`; restart the processes. |
| `guild-membership FAIL the bot is in no guild` | Bot invited to nothing, or the invite was revoked. | Re-invite with the minimum permissions. |
| `channel-read FAIL HTTP 403` | Missing View Channel or Read Message History, or an unmapped channel id. | Fix the channel permission overwrite; verify the `source_group` id. |
| `message-content FAIL` | Message Content intent disabled. | Enable it in the developer portal; restart the bot process. |
| `dm-self FAIL HTTP 403` | The account's DMs are closed or shares no guild with the bot. | Open DMs or keep a shared guild; the OTP outcome stays `DM_CLOSED`. |
| `SILENT_GROUP` alerts during the event | Wrong channel, missing permission or a disabled intent. | Run `discord-smoke` for that channel. |
| `OLDEST_BUCKET` alerts | Worker behind or stopped, or the AI stage is failing repeatedly. | Check the worker log and `GET /admin/backlog`. |
| `UNKNOWN_SENDER` alerts | Attendees or helpers posting from ids not on the roster. | Load or correct the roster; the messages stay preserved and flagged. |

## Checks

Before closing a change to this path:

```powershell
.venv\Scripts\python.exe -m pytest tests\test_discord_adapter.py tests\test_discord_intake_live.py tests\test_discord_dm_live.py tests\test_discord_smoke_live.py tests\test_discord_load_live.py -q
.venv\Scripts\python.exe -m ruff check backend tests
.venv\Scripts\python.exe -m mypy
.venv\Scripts\python.exe -m backend openapi --check
```
