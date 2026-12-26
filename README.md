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

## Quick start: local synthetic Android testing

Requires Python 3.12, Node, Android SDK/ADB and an authorized USB debug phone. From PowerShell at the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev,api,push]" -c constraints-api.txt -c constraints-push.txt
$testRoot = 'D:\ASEC-Local\testing'
$testProfile = Join-Path $testRoot 'deployment.toml'
python -m backend test-setup --root $testRoot
python -m backend --profile $testProfile doctor
python -m backend --profile $testProfile db-status
```

Start the API with `python -m backend --profile $testProfile serve-api` and simulated delivery with `python -m backend --profile $testProfile deliver` in separate terminals. In another terminal, export settings and start Metro:

```powershell
$env:ASEC_ANDROID_CONFIG = Join-Path $testRoot 'android-debug.json'
python -m backend --profile $testProfile android-config --to $env:ASEC_ANDROID_CONFIG
npm --prefix app ci
adb reverse tcp:8765 tcp:8765
adb reverse tcp:8081 tcp:8081
npm --prefix app start -- --host 127.0.0.1
```

Build and install from a separate terminal:

```powershell
Push-Location app\android
try { .\gradlew.bat assembleDebug } finally { Pop-Location }
adb install -r app\android\app\build\outputs\apk\debug\app-debug.apk
```

Use the debug synthetic identity selector and configured development login secret. The full procedure, teardown and reset are in [Testing](docs/TESTING.md).

## Verification

From the repository root:

```powershell
python -m pytest
ruff check .
mypy
python -m backend openapi --check
git diff --check
```

From `app/`: `npm test -- --runInBand`, `npm run typecheck`, `npm run lint`, and `npm run test:integration`.

## Documentation

- [Requirements baseline](docs/SRS.md) and [approved decisions](docs/DECISIONS.md)
- [Deployment](docs/DEPLOYMENT.md), [operations](docs/OPERATIONS.md), and [release](docs/RELEASE.md)
- [Architecture](docs/ARCHITECTURE.md), [authorization](docs/AUTHORIZATION.md), [database](docs/DATABASE.md), and [testing](docs/TESTING.md)
- [Known gaps](docs/KNOWN_GAPS.md), [dormant AI architecture](docs/AI.md), and [API contract](docs/api/README.md)

Never commit secrets, Firebase configuration, signing keys, real roster data or operational databases.
