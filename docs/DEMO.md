# Demo pipeline

`python -m backend demo-pipeline --db <new database path>` creates one fresh
fake database and drives the real ASEC pipeline end to end. It exists so a
reviewer can open populated dashboards without Discord, a real model, or any
manual data entry.

**The models are scripted fakes, not AI.** The classifier and proposal
generator are small deterministic Python objects in `backend/demo.py`; their
responses carry `model_id=demo-scripted`. They go through the same contract
validation as a real adapter. The push provider is also a recording fake. No
real Discord or AI endpoint is contacted and no network call is made.

## Safety gates

The command refuses to run, writing nothing, when:

- the database path is inside the repository;
- the database path already exists;
- `ASEC_PRODUCTION` is set to a non-blank value.

It writes only to the path you pass. All pipeline timing is injected, so two
runs produce the same stage counts and the same trace (excluding the database
path and the services' own human-action timestamps).

## What it does

The demo replays three synthetic Discord groups (30 messages) through the real
services:

1. ingestion (messages, senders, mentions, group auto-registration);
2. the per-group durable clock and bucket formation (one bucket per group);
3. relevance classification, including a deliberate first-attempt transport
   failure that is recorded as retryable and retried — it is never recorded as
   `IRRELEVANT`;
4. proposal generation;
5. human review actions (accept, edit, reject, leave pending, cross-vertical
   approval by the other vertical's head, and one recorded unauthorized
   attempt);
6. volunteer agreement/claim and work-status transitions;
7. notification delivery, including one provider failure that is retried on the
   next delivery tick.

The scripted classifier fails once on purpose. The first bucket therefore shows
`AWAITING_RECOVERY`/`RETRYING` on `tick-2` and `PROCESSED`/`CLASSIFIED` on
`tick-3`.

### Stages and expected counts

Each line is printed after its step:

| stage | messages | buckets | relevance rel/irr/failed | proposals | notes |
|---|---|---|---|---|---|
| `ingest-group-1` | 10 | 0 | 0/0/0 | 0 | first group stored |
| `tick-1` | 10 | OPEN 1 | 0/0/0 | 0 | bucket assigned, not closed yet |
| `tick-2` | 10 | AWAITING 1 | 0/0/1 | 0 | scripted classifier fails first call |
| `ingest-group-2` | 20 | 1 | 0/0/1 | 0 | second group stored |
| `tick-3` | 20 | PROCESSED 1, OPEN 1 | 7/3/1 | 4 | bucket 1 retried and classified |
| `ingest-group-3` | 30 | 2 | 7/3/1 | 4 | third group stored |
| `tick-4` | 30 | PROCESSED 2, OPEN 1 | 13/7/1 | 8 | bucket 2 classified |
| `tick-5` | 30 | PROCESSED 3 | 19/11/1 | 12 | bucket 3 classified |
| `human-actions` | 30 | 3 | 19/11/1 | accepted 9, rejected 1, pending 2 | 8 tasks, 12 accepted assignments, 1 denial |
| `delivery-1` | 30 | 3 | 19/11/1 | — | one notification `FAILED`, retryable |
| `delivery-2` | 30 | 3 | 19/11/1 | — | the retry succeeds; no notification left failed |

The pipeline closes a bucket on the tick *after* the one that assigns it, which
is why the first and last buckets need a settle tick.

## Who to sign in as

`serve-api --dev-otp` signs a person in by roll number. The demo roster is
created by the existing `seed-fake` service with fake roll numbers and
`fake-` prefixed Discord ids:

| roll number | role | what to look at |
|---|---|---|
| `fake-FC-01`, `fake-FCO-01` | FC / FCO | `/festival/overview` and `/festival/heads`: 3 verticals (PR, ATS, Security), 3 Heads and 8 active tasks; `/dashboard/admin` is refused |
| `fake-AH-PR-01` | Assistant Head, PR | review queue (2 pending proposals) and 5 created tasks |
| `fake-AH-ATS-01` | Assistant Head, ATS | ATS review/tasks and the cross-vertical request |
| `fake-VOL-PR-01-01` | Volunteer, PR | own tasks (2), claimable open tasks (2), notifications |
| `fake-VOL-ATS-01-01`, `fake-VOL-PR-01-02`, `fake-VOL-ATS-01-02`, `fake-VOL-PR-02-01` | Volunteers | claimed/completed work and notifications |
| `fake-HEAD-PR` | Head, PR | 6 people and 6 tasks, including cross-vertical work |

The fake roster has 24 active accounts and no Admin account. Any non-Admin
account, including FC, FCO and volunteers, opening `/dashboard/admin` is refused
by the server (403), not just hidden in the UI. The other seeded accounts follow
the same hierarchy: Heads for ATS and Security, two AHs and four Volunteers per
vertical, with FC and FCO having no manager or vertical.

### One deviation worth knowing

Group registration uses the real ingest auto-registration, then the demo issues
one configuration write:

```sql
UPDATE source_group SET vertical_id = ? WHERE discord_channel_id = ?
```

The production CSV importer (`group_import`) requires 17–20 digit Discord
channel ids, while this demo uses readable `fake-channel-*` ids. The write sets
the same vertical mapping the importer would set; it does not insert pipeline
rows or bypass any service logic.

## Run it

Use a new path outside the repository (PowerShell):

```powershell
python -m backend demo-pipeline --db "$env:TEMP\asec-demo.db"
```

Then serve that database:

```powershell
$env:ASEC_DB_PATH="$env:TEMP\asec-demo.db"
python -m backend serve-api --dev-otp --port 8765
```

Open `http://127.0.0.1:8765/healthz` and sign in at the dev-OTP endpoint with a
roll number from the table above. The command also prints this exact serve
command, plus a short "what to look at" line per roll number.

To re-run, pass a new path (or delete the old file first); an existing database
is refused so the demo can never mix with real or previous state.
