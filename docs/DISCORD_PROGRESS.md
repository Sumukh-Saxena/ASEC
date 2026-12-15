# Discord live path progress

Branch `feat/discord-live`, cut from `main` at `b76dc56`. No SRS edit, no
migration added.

## Steps

| Step | Scope | State |
|---|---|---|
| D1 | OTP DM sender hardened: sanitised outcome, bounded 429 retries, no secret in logs/repr | closed |
| D2 | Admin visibility of OTP failures: `/admin/otp-deliveries`, dashboard counts | closed |
| D3 | Intake/verify hardening: unknown senders flagged, never proposal-eligible | closed |
| D4 | `discord-smoke` pass/fail readiness table, optional DM probe | closed |
| D5 | Health snapshot, alert rules, per-process suppression, live-tick wiring | closed |
| D6 | Loopback load checks (concurrent OTP DMs, 60-message classify) | closed |
| D7 | Operator runbook `docs/DISCORD_SETUP.md` | closed |

## Current step

All seven steps are closed on `feat/discord-live`; the work is committed and
pushed. Awaiting review.

## In flight

Nothing.

## Measured load (D6)

- 50 concurrent OTP DM sends, first 10 channel opens answered 429: all `SENT`,
  110 requests (50 opens + 10 retries + 50 posts), 10 injected no-op sleeps,
  about 2-4 s wall time per run. No secret in the captured log.
- 60 messages in one bucket: formation 0.02 s, relevance 0.02 s, 2 model calls,
  parts 40 + 20, 60 decisions.

## Checks at CLOSE

- `run_tests_chunked.py` 1..10: 264, 158, 222, 263, 212, 281, 242, 204, 448,
  163 passed = 2457 passed, 0 failed.
- `ruff check backend tests scripts`: clean.
- `mypy`: clean, 57 source files.
- `python -m backend openapi --check`: up to date.

## Next action

Owner-only, no code change pending: run `discord-smoke` against the real guild
and channel, then `run-live --once`, following `docs/DISCORD_SETUP.md`.
