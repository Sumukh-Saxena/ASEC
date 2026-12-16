# Real-phone pilot checklist

**Owner-run test.** This checklist verifies the ASEC Android authentication and notification-delivery path against a real local backend and physical Android devices.

The test uses:
- A fresh fake database.
- `serve-api --dev-otp`.
- Two physical Android phones, preferably, or two separate accounts.
- `adb reverse` for local device-to-host networking.
- The dedicated `deliver` process for FCM.

This is a development pilot, not a production deployment test.

## 1. Prerequisites

On the Windows development machine:

- Python 3.12 and the repository's `.venv`.
- Node.js 22.11 or newer.
- JDK 17 or newer.
- Android SDK and ADB.
- Two Android phones with USB debugging enabled.
- Firebase `google-services.json` for the ASEC Android package.
- Firebase service-account JSON for the same Firebase project.

Never commit either Firebase file or copy their contents into logs, issues or chat.

## 2. Prepare a fresh fake database

Open PowerShell in the repository root.

```powershell
Set-Location C:\asec

$DbDirectory = "C:\asec-pilot"
New-Item -ItemType Directory -Force $DbDirectory | Out-Null

$Db = Join-Path $DbDirectory (
    "pilot-" + (Get-Date -Format "yyyyMMdd-HHmmss") + ".db"
)

$env:ASEC_DB_PATH = $Db

.venv\Scripts\python.exe -m backend seed-fake --db $Db
```

The database must be outside the repository and must not already exist.

`seed-fake` creates the schema, migrations, fake verticals and fake roster.

Use these two accounts:

| Account | Role | Vertical |
|---|---|---|
| `fake-AH-PR-01` | AH | PR |
| `fake-VOL-PR-01-01` | Volunteer | PR |

The fake OTP is printed by the development API process. No real Discord OTP delivery is involved.

## 3. Prepare FCM delivery

Install the optional API and push dependencies if they are not already installed.

```powershell
.venv\Scripts\python.exe -m pip install -c constraints-api.txt -e ".[api]"

.venv\Scripts\python.exe -m pip install -c constraints-push.txt -e ".[push]"
```

Place the Firebase application configuration at:

```text
app/android/app/google-services.json
```

Keep the backend service-account file outside the repository, for example:

```text
C:\asec-secrets\fcm-service-account.json
```

Load the service account into the environment:

```powershell
$env:FCM_SERVICE_ACCOUNT_JSON = Get-Content -Raw `
    C:\asec-secrets\fcm-service-account.json
```

Do not echo this variable.

The application configuration and backend service account must belong to the same Firebase project.

## 4. Start the API

Use Terminal 1.

Ensure the database environment variable is set:

```powershell
$env:ASEC_DB_PATH = $Db
```

Start the development API:

```powershell
.venv\Scripts\python.exe -m backend serve-api `
    --dev-otp `
    --host 127.0.0.1 `
    --port 8765
```

Leave this terminal running.

The API must use the same database as the delivery process.

## 5. Connect the phones using ADB reverse

Connect both Android phones using USB.

Check connected devices:

```powershell
adb devices -l
```

For each device, enable USB debugging and authorize the computer.

For one device:

```powershell
adb reverse tcp:8765 tcp:8765
```

For two devices, explicitly target each serial:

```powershell
adb -s DEVICE_1_SERIAL reverse tcp:8765 tcp:8765

adb -s DEVICE_2_SERIAL reverse tcp:8765 tcp:8765
```

Verify:

```powershell
adb -s DEVICE_1_SERIAL reverse --list
adb -s DEVICE_2_SERIAL reverse --list
```

Both devices should have port 8765 reversed.

## 6. Configure the Android application

Open:

```text
app/src/config.local.ts
```

Set:

```typescript
export const API_BASE_URL = 'http://127.0.0.1:8765';
```

This file is local and git-ignored.

The debug network security configuration currently permits cleartext only to `10.0.2.2`.

Open:

```text
app/android/app/src/debug/res/xml/network_security_config.xml
```

Change the allowed domain to:

```xml
<domain includeSubdomains="false">127.0.0.1</domain>
```

Keep the base configuration denying cleartext traffic to every other destination.

This change applies only to debug builds.

## 7. Build and install the application

From the application directory:

```powershell
Set-Location C:\asec\app

npm ci
npm run build:android
```

The debug APK should be generated at:

```text
android/app/build/outputs/apk/debug/app-debug.apk
```

Install it on both devices:

```powershell
adb -s DEVICE_1_SERIAL install -r android/app/build/outputs/apk/debug/app-debug.apk

adb -s DEVICE_2_SERIAL install -r android/app/build/outputs/apk/debug/app-debug.apk
```

Start Metro if required by the debug build:

```powershell
npm start
```

Launch ASEC on both phones.

## 8. Sign-in test

Use the following arrangement:

**Phone 1:**
1. Open ASEC.
2. Enter `fake-AH-PR-01`.
3. Request an OTP.
4. Read the development OTP from the API terminal.
5. Enter the OTP.
6. Verify that the signed-in home screen appears.
7. Accept the notification permission prompt.

**Phone 2:**
1. Open ASEC.
2. Enter `fake-VOL-PR-01-01`.
3. Request an OTP.
4. Read its OTP from the API terminal.
5. Enter the OTP.
6. Verify that the signed-in home screen appears.
7. Accept the notification permission prompt.

Check the notification status displayed on both phones.

Expected:

```text
Notifications: on
```

If Firebase is unavailable or permission is denied, record the actual state rather than treating it as a successful push test.

## 9. Start the delivery process

Open Terminal 2.

Set the same database path and service-account environment variable:

```powershell
$env:ASEC_DB_PATH = $Db

$env:FCM_SERVICE_ACCOUNT_JSON = Get-Content -Raw `
    C:\asec-secrets\fcm-service-account.json
```

Start the dedicated delivery process:

```powershell
.venv\Scripts\python.exe -m backend deliver
```

Leave it running.

Important:
- Only one delivery process may run against this database.
- `deliver` does not create or migrate the database.
- It only sends eligible pending notifications.
- It does not generate tasks or notifications itself.

## 10. Exercise the notification path

Use the authorized AH account to create a test task through the existing backend API (`POST /tasks`), assigning it to the fake volunteer.

The application does not currently expose task creation, so this step is performed through the backend API.

Verify that:
1. The task is created successfully.
2. The appropriate notification is staged for the recipient.
3. The delivery process attempts the notification.
4. The delivery output reports the actual result.

Example successful delivery output:

```text
attempted=1 sent=1 retrying=0 exhausted=0
```

Do not assume that a successful delivery count proves the phone displayed the notification.

Check the recipient phone for the actual notification.

Also check the backend notification state and attempt ledger.

If the task API cannot produce a pending notification, stop and record that as a blocker. Do not insert notification rows manually to manufacture a passing result.

## 11. Phone behaviour checks

Perform the following checks on both devices:

- Sign out and sign in again.
- Close and reopen the application.
- Verify session restoration.
- Verify push registration after session restoration.
- Verify notification permission behaviour.
- Verify that the inbox remains usable when push is unavailable.
- Verify that signing out deactivates the device's push endpoint.

Where practical, repeat the delivery test with the application in the foreground and background.

Record whether the notification is received, delayed or missing.

## 12. Cleanup

Stop the API and delivery processes using Ctrl+C.

Remove the ADB reverse mappings:

```powershell
adb -s DEVICE_1_SERIAL reverse --remove tcp:8765

adb -s DEVICE_2_SERIAL reverse --remove tcp:8765
```

Verify:

```powershell
adb -s DEVICE_1_SERIAL reverse --list
adb -s DEVICE_2_SERIAL reverse --list
```

If a public HTTPS tunnel was used as a fallback, stop the tunnel and revoke its temporary exposure.

Restore the debug network security configuration if the local pilot changes are no longer required.

Do not commit local Firebase configuration or credentials.

## 13. Failure report

Record each failure with:

- Phone model and Android version.
- Application build/commit.
- Account role used.
- Exact action performed.
- Expected behaviour.
- Actual behaviour.
- API response or HTTP status, if available.
- Delivery attempt outcome.
- Relevant sanitized logs.
- Whether the failure is reproducible.

Never include OTPs, session tokens, FCM registration tokens, service-account contents, phone numbers or other personal information.

---

**STOP HERE.**

The owner runs this checklist on physical devices and returns the observed failures.

Do not extend the implementation, add features or claim real-device verification until those results are available.