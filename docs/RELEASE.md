# Android release build and signing

This guide builds a signed Android APK for owner-controlled distribution. It does not publish the app to an app store. S11 uses an owner-managed release key; Codex must not access that key or its passwords.

## Protect the release key

**Back up the release keystore and passwords securely. If the signing key is lost, volunteers must uninstall and reinstall the app to move to a build signed with a replacement key. Android will not accept an update signed with a different key over the installed app.**

Generate the keystore outside the repository. `keytool` prompts for passwords because none are passed on the command line:

```powershell
New-Item -ItemType Directory -Force -Path "$env:USERPROFILE\.asec"
keytool -genkeypair -v `
  -keystore "$env:USERPROFILE\.asec\asec-release.jks" `
  -alias asec-release -keyalg RSA -keysize 2048 -validity 10000
```

Store the keystore in a private location outside the repository. Keep an encrypted backup under owner control. Never email it, commit it, place it under `app/android`, or put password values in project `gradle.properties`.

## Configure signing

Supply all four values through the Gradle user properties file outside the repository (normally `$env:USERPROFILE\.gradle\gradle.properties`) or through environment variables. The environment names are `ASEC_RELEASE_STORE_FILE`, `ASEC_RELEASE_STORE_PASSWORD`, `ASEC_RELEASE_KEY_ALIAS`, and `ASEC_RELEASE_KEY_PASSWORD`. The corresponding Gradle user property names are `asecReleaseStoreFile`, `asecReleaseStorePassword`, `asecReleaseKeyAlias`, and `asecReleaseKeyPassword`.

The store file must be an absolute, readable path outside the repository. Keep the user properties file protected by the operating system account. Do not pass signing values with `-P`, put them in project files, print them, or include them in build logs. If any value is missing, a release build stops with the missing variable names; it never uses the debug signer. Debug builds continue to use the development debug keystore.

The release keystore must stay the same for every update distributed to existing installations. Record its certificate fingerprint in the owner’s secure release records after verification; the fingerprint is public certificate metadata, not a password.

## Versioning

Android’s release version is defined only in `app/android/release-version.properties`. The initial values are `versionName=1.0` and `versionCode=1`; `package.json` is Node package metadata and is not the Android release version.

For each distributed APK, increase `versionCode` by exactly one and never reuse or decrease it. Change `versionName` to the corresponding user-facing release (use `MAJOR.MINOR.PATCH` for subsequent releases). Commit the version change with the release source before building.

## Build from a short path

Windows builds can encounter path-length issues in this checkout. Use a temporary drive alias to the existing checkout; do not copy the repository. Replace the example source path with the actual checkout path:

```powershell
subst R: "D:\path\to\ASEC Build Lab"
Set-Location R:\app
npm.cmd run build:android:release
```

Before building, export the intended HTTPS profile's Android settings to a new external file and set `ASEC_ANDROID_CONFIG` to its absolute path. See [Deployment](DEPLOYMENT.md) for the commands. The release build requires matching Firebase Android configuration and excludes debug cleartext and the synthetic identity selector.

The APK is written to `app/android/app/build/outputs/apk/release/app-release.apk`. Verify its signature and embedded version with the Android SDK build tools:

```powershell
$apk = "android\app\build\outputs\apk\release\app-release.apk"
& "$env:ANDROID_HOME\build-tools\37.0.0\apksigner.bat" verify --print-certs $apk
& "$env:ANDROID_HOME\build-tools\37.0.0\aapt2.exe" dump badging $apk | Select-String "package:"
```

The signature command must succeed and show the expected signing certificate fingerprint. The package line must show `com.asec.app`, the expected version name, and the expected version code. Inspect the merged release manifest at `android/app/build/intermediates/merged_manifest/release/processReleaseMainManifest/AndroidManifest.xml`; confirm `android:usesCleartextTraffic="false"`. Never distribute an APK that fails any of these checks.

After verification, remove the short-path alias:

```powershell
Set-Location $env:TEMP
subst R: /d
```

## Distribution notes

Give volunteers only the verified APK through an owner-approved private distribution channel. Tell them the release name and code. A later update must be signed by the same keystore; otherwise Android requires uninstall/reinstall and uninstalling removes app-local state. Keep the previous APK and the owner’s secure key backup until the new version has been checked on a phone. No store listing or automated publishing is configured by this repository.

## Release-freeze checklist

This is an owner-run checklist, not evidence that release is ready. Record UTC date, responsible person and redacted evidence for every row. Any `PENDING` or `FAIL` blocks freeze sign-off.

| Check | Status | Date (UTC) | Responsible person | Evidence |
|---|---|---|---|---|
| Owner-signed APK passes `apksigner verify --print-certs`; package, version name, version code, certificate fingerprint, release manifest with `usesCleartextTraffic=false`, and APK SHA-256 are recorded. | PENDING | | | |
| A second Android phone completes the dry run using the same APK; recompute/confirm its SHA-256 and record phone model/Android version and smoke-test result. | PENDING | | | |
| Disposable synthetic backup/restore drill completes with all database-using processes stopped, restore to a new path and service verification. Never restore over the live database. | PENDING | | | |
| Production hostname, HTTPS certificate and external `https://<production-hostname>/readyz` check are verified. | PENDING | | | |
| Firebase and Discord credentials remain untouched during preparation. Never read, print, or copy credential values into this record. | PENDING | | | |
| API compatibility is confirmed: backend changes are additive; existing response field names, types and meanings remain; app tolerates unknown additional fields. | PENDING | | | |
| Backend full suite, Linux `systemd-analyze verify`, deployed Caddy check and full-history secret scan have recorded outcomes. | PENDING | | | |
| Owner has filled actual event, API/database, delivery and release primary/backup contacts and recorded who to call. | PENDING | | | |

Freeze production code, schema, configuration and dependency changes before the event readiness review and throughout the event window. Only the event lead may approve an emergency exception, with reason, tested backup, rollback owner and verification plan recorded. Release decision stays `PENDING` until all applicable checks pass. This checklist does not itself perform any phone, backup, host, credential or secret-scan verification.

### Contacts and evidence

The owner must fill these fields with actual contacts; no names or numbers are prefilled. Keep completed contact details in the approved access-controlled location.

| Responsibility | Primary contact name | Primary phone / call channel | Backup contact name | Backup phone / call channel |
|---|---|---|---|---|
| Event lead / freeze authority | | | | |
| API and database operator | | | | |
| Worker and delivery operator | | | | |
| Release owner | | | | |
| Communications contact | | | | |
