# ASEC

ASEC is IIT Jodhpur’s festival coordination system. It turns operational Discord messages into backend-managed work while providing role-based dashboards, task assignment and tracking, cross-vertical coordination, and notifications. Each installation serves one active festival edition with its own profile and independent database.

**AI processing remains dormant.** Google Sign-In is the active sign-in path. Discord OAuth linking and `/task` are optional. The Android client talks only to the backend API; the backend owns authorization and authoritative state.

## Architecture

```mermaid
flowchart LR
  Android[Android app] --> API[Backend API]
  Discord[Discord] --> Ingest[Ingestion integration]
  Ingest --> DB[(Festival SQLite database)]
  API --> DB
  Delivery[Delivery process] --> DB
  Delivery --> FCM[Firebase Cloud Messaging]
```

Production and deployed staging use HTTPS. The approved local exception is limited to a debug Android build over `http://localhost:8765` via ADB reverse, explicitly testing profile, verified synthetic database and loopback-only backend. Release builds exclude this exception and the development identity selector.

## Project structure

| Directory/file | Contents |
|---|---|
| `backend/` | Python API, domain services, deployment profiles, SQLite migrations and CLI |
| `app/` | React Native Android application |
| `deploy/` | Example profiles and Windows/Linux service templates |
| `tests/` | Backend tests and synthetic integration fixtures |
| `docs/` | Requirements, decisions, operations and engineering references |

## Quick start

On Windows with Python 3.12, Node and the Android SDK, install dependencies and initialize the synthetic environment once. Use a new profile for each festival edition.

```powershell
Set-Location D:\ASEC
python -m venv .venv
$python = 'D:\ASEC\.venv\Scripts\python.exe'
& $python -m pip install -e '.[dev,api,push]' -c constraints-api.txt -c constraints-push.txt
npm --prefix app ci

$testRoot = 'D:\ASEC-Local\testing'
$profile = Join-Path $testRoot 'deployment.toml'
if (!(Test-Path -LiteralPath $profile)) {
    & $python -m backend test-setup --root $testRoot
}
& $python -m backend --profile $profile doctor
& $python -m backend --profile $profile db-status
```

Follow [Testing](docs/TESTING.md) for the four-terminal workflow, role switching and the complete regression commands.

## Documentation

- [Requirements baseline](docs/SRS.md) and [approved decisions](docs/DECISIONS.md)
- [Deployment](docs/DEPLOYMENT.md), [operations](docs/OPERATIONS.md), and [release](docs/RELEASE.md)
- [Architecture](docs/ARCHITECTURE.md), [authorization](docs/AUTHORIZATION.md), [database](docs/DATABASE.md), and [testing](docs/TESTING.md)
- [Known gaps](docs/KNOWN_GAPS.md), [dormant AI architecture](docs/AI.md), and [API contract](docs/api/README.md)

Never commit secrets, Firebase configuration, signing keys, real roster data or operational databases.
