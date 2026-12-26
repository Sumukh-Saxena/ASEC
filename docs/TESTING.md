# Testing and verification

Use synthetic identities and an isolated database for local rehearsals. The integration suite starts its own backend and uses simulated delivery. It requires no live Firebase, Discord, FCM or AI service.

## Automated checks

```powershell
Set-Location D:\ASEC
$python = 'D:\ASEC\.venv\Scripts\python.exe'

& $python -m pytest
& .\.venv\Scripts\ruff.exe check .
& $python -m mypy
& $python -m backend openapi --check
npm --prefix app run typecheck
npm --prefix app run lint
npm --prefix app run test:integration
npm --prefix app test -- --runInBand
git diff --check
```

Run `& $python -m backend openapi` after API contract changes, then repeat the check. See the [README](../README.md) for dependency installation.

## Single-phone synthetic sandbox

Use four PowerShell terminals and an authorized USB debugging connection. If the existing synthetic database has pending migrations, stop all writers and use the [upgrade procedure](DATABASE.md) against the verified testing database before starting the API.

### Terminal 1 — API

```powershell
Set-Location D:\ASEC
$python = 'D:\ASEC\.venv\Scripts\python.exe'
$testRoot = 'D:\ASEC-Local\testing'
$profile = Join-Path $testRoot 'deployment.toml'

if (!(Test-Path -LiteralPath $profile)) {
    & $python -m backend test-setup --root $testRoot
}

& $python -m backend --profile $profile doctor
& $python -m backend --profile $profile db-status
& $python -m backend --profile $profile serve-api
```

### Terminal 2 — simulated delivery

```powershell
Set-Location D:\ASEC
$python = 'D:\ASEC\.venv\Scripts\python.exe'
$profile = 'D:\ASEC-Local\testing\deployment.toml'
& $python -m backend --profile $profile deliver
```

### Terminal 3 — Android settings, ADB and Metro

```powershell
Set-Location D:\ASEC
$python = 'D:\ASEC\.venv\Scripts\python.exe'
$testRoot = 'D:\ASEC-Local\testing'
$profile = Join-Path $testRoot 'deployment.toml'
$env:ASEC_ANDROID_CONFIG = Join-Path $testRoot 'android-debug.json'

& $python -m backend --profile $profile android-config --to $env:ASEC_ANDROID_CONFIG
npm --prefix app ci
adb devices
adb reverse tcp:8765 tcp:8765
adb reverse tcp:8081 tcp:8081
npm --prefix app start -- --host 127.0.0.1
```

If Android config export refuses an existing output file, use a new path under the same testing root and set `ASEC_ANDROID_CONFIG` to that path in both Android terminals.

### Terminal 4 — debug APK

```powershell
Set-Location D:\ASEC
$env:ASEC_ANDROID_CONFIG = 'D:\ASEC-Local\testing\android-debug.json'
Push-Location app\android
try {
    .\gradlew.bat assembleDebug
    if ($LASTEXITCODE -ne 0) { throw 'Debug build failed.' }
} finally {
    Pop-Location
}
adb install -r app\android\app\build\outputs\apk\debug\app-debug.apk
```

Open **Debug · Synthetic identities**, select the person by role and name, and enter the locally configured development login secret in **Development secret**. Its protected setting is `ASEC_DEV_LOGIN_SECRET` in `D:\ASEC-Local\testing\secrets.env`. Use the value privately on the phone. Sign out and choose the next identity to switch roles. Every identity uses the same profile, sandbox database and simulated delivery process.

## Acceptance rehearsal

| Role | Selector name | Synthetic roll number |
|---|---|---|
| FC | Synthetic Festival Chief | `fake-FULL-FC` |
| FCO | Synthetic Festival Coordinator 01 | `fake-FULL-FCO-01` |
| Head | Synthetic PR Head | `fake-FULL-HEAD-PR` |
| AH | Synthetic PR AH 01 | `fake-FULL-AH-PR-01` |
| Volunteer | Synthetic PR Volunteer 01-01 | `fake-FULL-VOL-PR-01-01` |
| Receiving Head and AH | Synthetic ATS Head and Synthetic ATS AH 01 | `fake-FULL-HEAD-ATS`, `fake-FULL-AH-ATS-01` |
| Missing phone | Synthetic ATS Volunteer 01-02 | `fake-FULL-VOL-ATS-01-02` |
| Admin | Synthetic Festival Admin | `fake-FULL-ADMIN` |

1. Sign in as the FC.
2. Open **Create task**, select **Synthetic PR Head**, and assign a uniquely named rehearsal task.
3. Sign out and select the PR Head. In **Incoming tasks**, find the same task and confirm the FC is shown as assigner.
4. Accept the assignment. Open **Delegate work**, select **Synthetic PR AH 01**, and confirm.
5. Sign in as PR AH 01 and open the task in **Incoming tasks**.
6. Accept the delegated work and delegate it to **Synthetic PR Volunteer 01-01**.
7. Sign in as that volunteer and open **My tasks**.
8. Accept, start, and complete the delegated assignment.
9. Switch back through the AH and Head. Open **Delegated tasks**, verify the completed child, then explicitly start and complete each leader's own responsibility in that order.
10. Sign in as the FC and verify from **Created tasks** that the same task retains its original Head assignment and shows the downstream progress.
11. Open **Notifications** at each step and verify the assignment, delegation, and progress notices reach the intended recipients.
12. Open **Organization directory** as the FC and as the FCO. Select each vertical and follow its Head → AH → volunteer paths. Verify the shared AH and shared volunteer through PR and LOG.
13. Open an AH or volunteer by name. Verify **Assigned tasks** appears above **Team members** and that the view supplies no task mutation controls.
14. Tap the separate circular phone action beside PR AH 01. Verify the native dialer opens with the saved number and return without placing the call.
15. In ATS, open Volunteer 01-02 before adding any phone. Verify **No number yet** and no dial action.
16. As PR AH 01, create a cross-vertical request directed to ATS. Check that it stays pending.
17. Check the ATS Head and ATS AH inboxes for the approval notice.
18. Check the FCO inbox for the absence of an ordinary approval notice for this request.
19. As PR AH 01, open the pending request from **Created tasks**, choose **Escalate to FCO**, and submit a title and reason.
20. Sign in as the FCO. Open the escalation notice and use **Decide approval request**, or confirm that the escalated request appears in **Approvals**.
21. Decide from one eligible account. Switch to another eligible account and confirm the recorded outcome is final for ordinary decisions. For a denial override, use a second request, deny it as a receiving leader, explicitly escalate from the creator view, and supply a reason in the FCO escalation. The API concurrency tests cover simultaneous decisions.
22. As the FCO, choose **Assign vertical task**, select PR and explicitly assign a task to the PR Head. Confirm it appears in the Head's incoming list.
23. As the FCO, verify **Created tasks** shows that task and its assignees. Edit, reassign, and cancel an unfinished task. Verify the Head cannot manage those fields, and can accept and delegate a separately assigned task.

Repeat with the FC assigning the FCO, who delegates through a Head and AH, to exercise the longer path.

## Stop and reset the sandbox

Stop Metro, delivery and API with **Ctrl+C** in their terminals. Stop other database users and scheduled runs. To remove the USB forwarding rules, run:

```powershell
adb reverse --remove tcp:8765
adb reverse --remove tcp:8081
```

Reset is destructive and is reserved for a verified synthetic database. After checking the edition ID and confirming the database is disposable, run the following. An older schema requires migration before reset.

```powershell
Set-Location D:\ASEC
$python = 'D:\ASEC\.venv\Scripts\python.exe'
$profile = 'D:\ASEC-Local\testing\deployment.toml'
& $python -m backend --profile $profile db-status
$edition = Read-Host 'Enter the verified synthetic edition ID'
& $python -m backend --profile $profile db-reset --confirm $edition
& $python -m backend --profile $profile db-status
```

Reset recreates the current synthetic roster automatically. Re-export Android settings when the identity list or configuration changes. The backend validates synthetic provenance, the testing profile and loopback-only authentication. Production release builds exclude the selector and the debug HTTP exception.
