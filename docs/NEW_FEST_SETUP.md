# New-Fest Setup Guide

ASEC uses **one deployment and one database per festival** (no multi-tenancy).
All festival-specific values are supplied through environment configuration
with no hard-coded festival names, email domains, or Discord guild IDs.

## Required per-fest configuration

Copy `.env.example` (or `deploy/asec.env.example`) to your deployment's
environment file (never commit real secrets):

| Variable | Purpose |
| --- | --- |
| `FESTIVAL_ID` | Short stable identifier for retention/export metadata. |
| `FEST_NAME` | Human-readable festival name. |
| `ALLOWED_EMAIL_DOMAIN` | Bare institutional domain (e.g. `example.edu.in`), lowercased; Google sign-in requires `<roll>@<domain>`. |
| `PUBLIC_BASE_URL` | Public HTTPS base URL of the API (used for Discord OAuth2 callback `{PUBLIC_BASE_URL}/auth/discord/callback`). |
| `FIREBASE_PROJECT_ID` | Firebase project ID for Google ID token verification and FCM. |
| `FCM_PROJECT_ID` / `FCM_SERVICE_ACCOUNT_JSON` | Firebase Cloud Messaging credentials for push delivery. |
| `DISCORD_GUILD_ID` | Numeric ID of the festival's Discord server. |
| `DISCORD_BOT_TOKEN` | Bot token (used for guild membership check on Connect Discord and slash-command registration). |
| `DISCORD_CLIENT_ID` | Discord application OAuth2 client ID. |
| `DISCORD_CLIENT_SECRET` | Discord application OAuth2 client secret (backend only). |
| `DISCORD_PUBLIC_KEY` | 64-char hex Ed25519 public key for `/discord/interactions`. |
| `DISCORD_OAUTH_STATE_TTL_SECONDS` | Optional OAuth2 state TTL in seconds (default `600`). |
| `ASEC_PRODUCTION` | Set `true` in production. Refuses dev login and requires HTTPS `PUBLIC_BASE_URL`. |
| `ASEC_DB_PATH` | Path to this festival's SQLite database file. |

Leave `ASEC_DEV_LOGIN_ENABLED` unset/`false` in production. For local testing
only, set `ASEC_PRODUCTION=false`, `ASEC_DEV_LOGIN_ENABLED=true`, and a random
`ASEC_DEV_LOGIN_SECRET`.

## Step-by-step setup

1. **Create Firebase project** (one per fest or dedicated environment):
   - Enable Google Sign-In provider.
   - Register the Android app package and add SHA-1/SHA-256 fingerprints.
   - Place the per-fest `google-services.json` in `app/android/app/` (do not commit secrets).
   - Set `FIREBASE_PROJECT_ID`, `FCM_PROJECT_ID`, and `FCM_SERVICE_ACCOUNT_JSON`.
2. **Create/configure Discord application and bot**:
   - Create or invite the bot to the festival guild (`DISCORD_GUILD_ID`).
   - Add OAuth2 redirect URI: `{PUBLIC_BASE_URL}/auth/discord/callback` (`identify` scope).
   - Set Interactions Endpoint URL: `{PUBLIC_BASE_URL}/discord/interactions`.
   - Record `DISCORD_CLIENT_ID`, `DISCORD_CLIENT_SECRET`, `DISCORD_PUBLIC_KEY`, and `DISCORD_BOT_TOKEN`.
3. **Prepare the database**:
   - Run migrations against the new `ASEC_DB_PATH`.
   - Load verticals and the leader roster CSV (`discord_user_id` and volunteers are optional).
   - AHs add volunteers dynamically from the app once live.
4. **Register `/task` slash command** (available after Slice 6):
   - Run the registration script with the fest's `DISCORD_GUILD_ID` so verticals are registered as guild command choices.
5. **Run services**:
   - Run the API server (`serve-api`) and notification delivery (`deliver`).
   - Keep `READYZ_EXPECT_WORKER=false` when the dormant LLM pipeline (`run-live`) is not run.
   - Do **not** configure `AI_*` variables or run `run-live` unless activating the LLM pipeline.
