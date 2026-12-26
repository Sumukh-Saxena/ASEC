# Managed deployment

Each festival edition has an independent database and protected configuration. Use `D:\ASEC` for source and `D:\ASEC-Local` for configuration and operational data.

```text
D:\ASEC\
  backend\  app\  deploy\  docs\  tests\
D:\ASEC-Local\
  shared\firebase\
  deployments\<festival-edition-id>\
    deployment.toml  secrets.env  data\  roster\  backups\  logs\
  testing\
    deployment.toml  secrets.env  android-debug.json  data\  backups\  logs\
```

## New edition

```powershell
Set-Location D:\ASEC
$python = 'D:\ASEC\.venv\Scripts\python.exe'
$edition = 'my-fest-2027'
$localRoot = 'D:\ASEC-Local'
$deploymentRoot = Join-Path $localRoot "deployments\$edition"
$profile = Join-Path $deploymentRoot 'deployment.toml'
& $python -m backend deployment-init --root $localRoot --id $edition
```

`deployment-init` adds `deployments\<edition>` beneath the supplied base. Choose a new edition ID for every festival. Configure the scaffolded profile using [the example](../deploy/deployment.toml.example).

| Setting | Field or protected location |
|---|---|
| Festival name and edition | `[festival].name` and `[festival].id` in `deployment.toml` |
| Environment and institute sign-in | `[festival].environment`, `allowed_email_domain` and `timezone` |
| Backend HTTPS address | `[backend].public_url`. Use a valid TLS certificate and reverse proxy. Keep `host = "127.0.0.1"` behind a local proxy. |
| Database and backups | `[database].path` and `[database].backup_directory`. Relative paths resolve from the profile directory. |
| Firebase and Google OAuth | `[firebase].project_id`, `google_web_client_id`, and `client_config`. Place the matching public Android `google-services.json` under `shared\firebase` or an edition-specific protected path. Configure the package and app signing SHA fingerprints in the intended Firebase project, and enable Google as a sign-in provider. |
| Firebase server credentials | `[firebase].service_account` points to a protected server credential file. The app export uses public settings. |
| Notifications | `[modules].notifications = "fcm"` uses the selected Firebase project and service credential. Simulated delivery is for the testing profile only. |
| Discord | Set `[discord].enabled`, `guild_id`, `client_id` and `public_key` when enabling Discord. Add `DISCORD_BOT_TOKEN` and `DISCORD_CLIENT_SECRET` to the protected sibling `secrets.env`. |
| Proxy policy and rate limits | Set `[policy].trusted_proxy_cidrs` to the actual proxy path. Keep the generated `API_RATE_LIMIT_HMAC_KEY` in `secrets.env`. |
| Retention and notice | Set the approved `[policy]` retention and privacy notice fields for the edition. |
| Dormant modules | Keep `[modules].ai = false` and `dev_login = false` in deployed environments. |

Give the service account access to the profile, credentials and its operational directories. Restrict the credentials and real roster files to authorized operators. Use distinct profiles, databases and provider settings for testing, staging and production.

After configuring the profile:

```powershell
& $python -m backend --profile $profile db-init
& $python -m backend --profile $profile doctor
& $python -m backend --profile $profile db-status
```

Load real verticals and roster as described in [Database](DATABASE.md), then follow [Operations](OPERATIONS.md) and [Android release](RELEASE.md).

## Optional Discord

Configure the Discord application interaction endpoint at `https://<configured-hostname>/discord/interactions` and its OAuth redirect URL at `https://<configured-hostname>/auth/discord/callback`. Use the configured guild and the same app ID as the managed profile. Register the guild command after the owner enables and verifies the application.

```powershell
Set-Location D:\ASEC
& $python scripts/register_discord_commands.py --profile $profile
```

The API serves the linking and interaction routes. The standard managed startup consists of API and delivery. Live Discord ingestion and the AI pipeline remain dormant in this deployment.

## Switching editions

Stop the current API, delivery and scheduled database users using [Operations](OPERATIONS.md). Use the ID of an independently initialized edition.

```powershell
Set-Location D:\ASEC
$python = 'D:\ASEC\.venv\Scripts\python.exe'
$edition = Read-Host 'Enter the initialized festival edition ID'
$deploymentRoot = "D:\ASEC-Local\deployments\$edition"
$profile = Join-Path $deploymentRoot 'deployment.toml'
& $python -m backend --profile $profile db-status
& $python -m backend --profile $profile doctor
$env:ASEC_ANDROID_CONFIG = Join-Path $deploymentRoot ('android-release-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.json')
& $python -m backend --profile $profile android-config --to $env:ASEC_ANDROID_CONFIG
```

Confirm the edition in `db-status` and the intended HTTPS endpoint and Firebase project in the Android export. Start both services with that same profile, build the corresponding Android release, and verify sign-in and notification routing. Keep the former edition's profile, database and verified backups together. For an existing installation upgrade, use the database guide before starting either service.

For the synthetic rehearsal, the debug app uses http://localhost:8765 via ADB reverse and the verified synthetic database. Do not start an AI worker for normal deployment.
