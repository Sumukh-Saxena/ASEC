# Testing and verification

All development databases and identities must be synthetic. The implementation has offline backend, app and integration checks; no live AI/model service is needed for ordinary deployment or the standard offline suite.

## Automated checks

From the repository root:

```powershell
python -m pytest
ruff check .
mypy
python -m backend openapi --check
git diff --check
```

From `app/`:

```powershell
npm test -- --runInBand
npm run typecheck
npm run lint
npm run test:integration
```

The isolated operational documentation checks are `python -m pytest tests/test_s12_ops.py tests/test_s13_freeze_checklist.py tests/test_openapi.py`. CI runs the offline checks and builds Android where its configured environment permits.

## Single-phone synthetic sandbox

Use four PowerShell terminals from `D:\ASEC`. These commands use the repository virtual environment and the documented external synthetic root.

**Terminal 1 — initialize and start the backend API:**

```powershell
$python = 'D:\ASEC\.venv\Scripts\python.exe'
$testRoot = 'D:\ASEC-Local\testing'
$profile = Join-Path $testRoot 'deployment.toml'
& $python -m backend test-setup --root $testRoot
& $python -m backend --profile $profile doctor
& $python -m backend --profile $profile db-status
& $python -m backend --profile $profile serve-api
```

**Terminal 2 — simulated delivery:**

```powershell
$python = 'D:\ASEC\.venv\Scripts\python.exe'
$profile = 'D:\ASEC-Local\testing\deployment.toml'
& $python -m backend --profile $profile deliver
```

**Terminal 3 — app settings, ADB forwarding and Metro:**

```powershell
$python = 'D:\ASEC\.venv\Scripts\python.exe'
$testRoot = 'D:\ASEC-Local\testing'
$profile = Join-Path $testRoot 'deployment.toml'
$env:ASEC_ANDROID_CONFIG = Join-Path $testRoot 'android-debug.json'
& $python -m backend --profile $profile android-config --to $env:ASEC_ANDROID_CONFIG
npm --prefix app ci
adb reverse tcp:8765 tcp:8765
adb reverse tcp:8081 tcp:8081
npm --prefix app start -- --host 127.0.0.1
```

**Terminal 4 — build and install the Android debug app:**

```powershell
$env:ASEC_ANDROID_CONFIG = 'D:\ASEC-Local\testing\android-debug.json'
Push-Location app\android
try { .\gradlew.bat assembleDebug } finally { Pop-Location }
adb install -r app\android\app\build\outputs\apk\debug\app-debug.apk
```

On the connected USB phone, verify the app is the debug build, select each needed synthetic identity, and enter the development login secret configured in the protected testing `secrets.env`. Do not paste or record the secret. Confirm the app reaches `http://localhost:8765`, task actions use the same synthetic database, and notifications appear through simulated delivery without an FCM send. Switching synthetic identity signs out the old identity and clears app session state.

For a fresh sandbox, stop API and delivery first. Get the edition ID from `db-status`, then run:

```powershell
$python = 'D:\ASEC\.venv\Scripts\python.exe'
$profile = 'D:\ASEC-Local\testing\deployment.toml'
& $python -m backend --profile $profile db-reset --confirm '<edition-id-from-db-status>'
```

The backend must be loopback-only, explicitly testing, and bound to a verified synthetic DB. It rejects forwarded and non-loopback development authentication. No real external providers or production credentials are permitted. Production/deployed staging remain HTTPS; release builds exclude the exception and selector.

## Offline integration

`npm run test:integration` launches an isolated backend and exercises the app against real API behavior with synthetic data and simulated notifications. It does not require Firebase, Discord, FCM or an AI model provider.

## Scope of evidence

Record exact commands and observed results for each release candidate. Synthetic/local checks do not establish production provider connectivity, a physical USB rehearsal, deployment-host behavior, release signing or off-host recovery. See [Known gaps](KNOWN_GAPS.md).\n