# Push notifications in the ASEC app (Firebase Cloud Messaging)

Push is a **convenience**. The inbox is the guaranteed channel: if permission is
denied, Google services are missing, Firebase is not configured, or registration
fails, the app keeps working with no crash and no error screen. Nothing in the
app depends on push succeeding.

This page covers the app. The backend sender and the dedicated `deliver`
process are documented in `docs/PUSH_DELIVERY.md`; the app setup below must use
the same Firebase project as the backend service account.

## Where `google-services.json` goes

```
app/android/app/google-services.json
```

That file is **not in git** (the repository is public) and is already covered by
`app/.gitignore`:

```powershell
git check-ignore -v app/android/app/google-services.json
# app/.gitignore:86:**/google-services.json	app/android/app/google-services.json
```

Rules:

- The owner **hands the file to contributors privately**. It is never committed,
  pasted into an issue, attached to a chat, or copied into a prompt.
- **Each build clone needs its own copy.** A separate clone used for release
  builds (for example a short-path clone) must be given the file again.
- The Firebase file is *not* a secret in the Firebase sense — it identifies a
  project — but it is project-specific configuration and the repository is
  public, so it stays out of git anyway.

## What happens when the file is missing

`app/android/app/build.gradle` applies the Google services plugin **only when the
file exists**:

```groovy
if (file("google-services.json").exists()) {
    apply plugin: "com.google.gms.google-services"
}
```

Consequences, both verified:

- **File absent:** the build succeeds and the `:app:processDebugGoogleServices`
  task does not exist. The app runs with push reported as `unavailable`.
- **File present:** the build succeeds and `:app:processDebugGoogleServices`
  runs. The app registers its device token after sign-in.

The plugin version is `com.google.gms:google-services:4.6.0` in
`app/android/build.gradle`. It uses the Android Components variant API, so it
does not need the legacy variant API that this project has disabled.

## Checking a file without printing it

Never print the file. To check that it parses and belongs to this app:

```powershell
cd app
node -e "
const fs=require('fs');const p='android/app/google-services.json';
let parsed=false,matches=false,clients=0;
try{const j=JSON.parse(fs.readFileSync(p,'utf8'));parsed=true;
if(Array.isArray(j.client)){clients=j.client.length;
matches=j.client.some(c=>c?.client_info?.android_client_info?.package_name==='com.asec.app');}}catch(e){}
console.log(JSON.stringify({fileExists:fs.existsSync(p),parsesAsJson:parsed,expectedPackageMatches:matches,clientEntries:clients}));
"
```

Expected: `"fileExists":true,"parsesAsJson":true,"expectedPackageMatches":true`.
If `expectedPackageMatches` is `false`, the Firebase Android app was registered
with a different package name; the build will fail with
`No matching client found for package name`.

## Push states

`app/src/push/` owns the state machine; screens never call Firebase directly.

| State | Meaning |
|---|---|
| `unavailable` | Firebase is not configured (`google-services.json` missing) or Google services are missing. Push is off; nothing else changes. |
| `idle` | Signed out, or push was reset by sign-out. |
| `asking` | The one Android 13+ permission prompt for this sign-in is open. The screen shows one explanation line before it. |
| `denied` | Permission was denied. No token is requested, no API call is made, and the app does not ask again until the next sign-in. |
| `registering` | Fetching the FCM token and calling `POST /push-endpoints`. |
| `registered` | The backend stored the endpoint; its integer id is held in memory only. |
| `error` | Registration failed (network or server). One deferred retry runs after 30 seconds, and the next foreground retry is attempted once. Never a tight loop. |

The signed-in screen shows one quiet line: `Notifications: on`,
`Notifications: off` or `Notifications: unavailable`.

Lifecycle:

- The check runs **only after a successful sign-in**, never at app start.
- Session restore (app reopened while signed in) re-registers silently when
  permission is already granted, and does nothing when it is denied.
- Token refresh re-registers the new token automatically.
- The token follows the person who just authenticated: if a device token was
  previously stored for another person, `POST /push-endpoints` moves that same
  endpoint to the caller. The previous owner stops receiving through it and
  cannot deactivate it with `DELETE`.
- Sign-out calls `DELETE /push-endpoints/{endpoint_id}` **first**, then clears
  local state. A failed delete never blocks sign-out.

## Privacy

The device token, the endpoint id, notification titles and bodies, and data
payloads are never logged, never placed in an error, and never kept in
navigation state. The background handler does nothing with the message. The
console-leak test (`app/__tests__/security/console.test.tsx`) asserts that a
recognisable fake token, endpoint id and payload never reach console output.

## Testing with the Firebase console (only once a real file exists)

1. Put the real `google-services.json` in `app/android/app/`.
2. Build and install: `npm run build:android`, then install
   `android/app/build/outputs/apk/debug/app-debug.apk`.
3. Sign in and accept the notification permission.
4. In the Firebase console, open **Messaging** → **New campaign** →
   **Notifications** → **Send test message**.
5. Add the device's FCM token and send.

The registration token is deliberately not shown in the app and not logged. To
obtain it for a test message, use the token recorded by the backend for that
endpoint (an administrator action), or send to a topic if the project has one.
Nothing in this slice contacts a Firebase project; no real notification has been
verified.

## Troubleshooting

- **`No Firebase App '[DEFAULT]' has been created`**
  - `google-services.json` is missing from `app/android/app/` in *this* clone.
  - The file's package name is not `com.asec.app` (see the check above).
  - The Google services plugin and Gradle/AGP versions disagree: this project
    uses Gradle 9.4.1, AGP 9.2.1 and plugin 4.6.0. Do not copy snippets from
    older tutorials; the syntax depends on these versions.
  - The app reports this as `unavailable`, never a crash.
- **No permission prompt appears**
  - Android 13+ (API 33+) only; older versions need no prompt.
  - The prompt is asked once per sign-in. Deny, then sign out and in again to be
    asked again.
  - If it was denied permanently in system settings, only
    **Settings → Apps → ASEC → Notifications** can re-enable it.
- **Notifications are delayed or missing while the app is closed**
  - Battery optimisation is the usual cause. Exempt the app:
    **Settings → Apps → ASEC → Battery → Unrestricted** (wording varies by
    vendor).
  - Data-only messages are handled by the background handler only while the app
    process can start; the inbox remains the guaranteed channel.
- **Build fails with `Filename longer than 260 characters`**
  - Build from a short-path clone (for example `C:\asec`). Do not change code to
    work around Windows path limits.

## Google Sign-In Web client ID

Native Google Sign-In needs the Firebase project's OAuth 2.0 Web client ID to
obtain an ID token that Firebase Auth can verify. It is set as
`GOOGLE_WEB_CLIENT_ID` in `app/src/config.ts` and passed as the default
`webClientId` argument to `GoogleSignin.configure({ webClientId })` in
`app/src/auth/googleSignIn.ts`.

This ID is public client configuration (not a secret); `google-services.json`
remains untracked.
