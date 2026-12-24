# 📋 ASEC: AI-Assisted Event Coordination System

Turn fast-moving event chat into clear tasks that a human has checked.

> “Need two volunteers at Gate 3.” → proposed task → human review → assigned, notified and tracked

**AI suggests. The backend validates. A human confirms.**

## 🔄 How it works

```mermaid
flowchart TD
    A[💬 Message in a mapped Discord group] --> B[Stored and grouped into short time windows]
    B --> C{🤖 Relevant?}
    C -- No --> X[No proposal]
    C -- Yes --> D[📝 AI drafts a proposal]
    D --> E{👤 Reviewer: edit, accept or reject}
    E -- Reject --> X
    E -- Accept --> F[✅ Task or announcement]
    F --> G[🔔 Push notification]
```

1. **Capture:** messages from mapped groups are stored and bundled so the AI sees context.
2. **Interpret:** the AI only drafts. It never writes tasks itself. Without AI settings, messages are stored but no proposals are made.
3. **Review:** the sender of the source message (or an Admin) reviews it, can edit any field, and accepts or rejects. Review is not yet available in the Android app.
4. **Cross-vertical:** a Head’s task for another vertical goes live at once and that vertical’s Head is told. An AH’s task waits until an AH or Head of that vertical approves it. An FCO may also decide pending cross-vertical requests and, as an audited exception, reopen a denied one. The receiving Head can decline a Head-created task before anyone accepts, which cancels it and escalates the exception to an FCO. See [`docs/fcfco/CROSS_VERTICAL_FLOW.md`](docs/fcfco/CROSS_VERTICAL_FLOW.md).
5. **Deliver:** the people concerned get a notification.

AHs and Heads can also create tasks directly in the app.

### Life of a task

```mermaid
stateDiagram-v2
    state "Explicit assignment" as Ex
    Ex --> AWAITING
    AWAITING --> ACCEPTED
    AWAITING --> DENIED
    ACCEPTED --> NOT_STARTED
    NOT_STARTED --> IN_PROGRESS
    IN_PROGRESS --> COMPLETED
```

For **open** tasks, volunteers of the responsible vertical claim a place, which counts as accepting. The creator can cancel a task that isn't fully completed.

## 👥 Roles and sign-in

Roles are **Admin, Head, Assistant Head (AH), Volunteer, Festival Chief (FC) and Festival Coordinator (FCO)**, loaded from a roster. FC and FCO are organisation-wide roles with no manager and no vertical ownership. People sign in with their institute roll number; a one-time code arrives as a Discord DM from the ASEC bot.

## 🏗️ Architecture

```mermaid
flowchart LR
    P[📱 Android app] -- HTTPS --> R[Reverse proxy]
    R --> API[API]
    API --> DB[(SQLite)]
    W[Worker] --> DB
    N[Delivery] --> DB
    DC[Discord] <--> W
    W <--> AI[AI model]
    N --> FCM[Firebase] --> P
```

The server runs three processes: `serve-api`, `run-live` (worker) and `deliver`. See [`deploy/`](deploy/) for service templates. When AI is enabled, the worker calls the optional local model service (`python -m model_service`, fake or Ollama mode) — see [`docs/MODEL_SERVICE.md`](docs/MODEL_SERVICE.md).

## ✨ Features

- 💬 Discord message ingestion with optional AI relevance checks and task proposals
- ✅ Human review before a proposal becomes a task
- 🎯 Explicit assignments (with “Assigned by”) and open tasks
- 🔄 Accept, start, complete and reassign
- 🤝 Cross-vertical approvals, receiving-Head decline and FCO escalation/override
- 🔔 Push notifications that open the related item
- 👥 Progressive-disclosure “My team” view for Heads (AHs and AH tasks first; volunteers on explicit tap) and Assistant Heads
- 🎪 Festival Chief festival tasks and Festival Coordinator coordination views (read-only cross-vertical task detail, escalation state flow, Heads/AH contacts, no volunteer access)
- 🔐 Server-side, role-based access: Admin, Head, AH, Volunteer, FC, FCO

Incident and emergency management, voice input and attachments are **not** part of the MVP.

## 🧱 Stack

| Part | Technology | Folder |
|---|---|---|
| Backend | Python 3.12, SQLite | `backend/` |
| App | React Native (Android) | `app/` |
| Push | Firebase Cloud Messaging | |
| Tests | pytest, Jest | `tests/`, `app/__tests__/` |

## 🚀 Quick start (Windows PowerShell)

**Backend with fake data**

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev,api,push]" -c constraints-api.txt -c constraints-push.txt

$env:ASEC_DB_PATH = "$env:LOCALAPPDATA\ASEC\test.db"
New-Item -ItemType Directory -Force "$env:LOCALAPPDATA\ASEC"
python -m backend seed-fake --db $env:ASEC_DB_PATH
python -m backend serve-api --dev-otp --port 8000
```

`--dev-otp` prints sign-in codes in the terminal. It is for development only.

**App on a USB-connected phone**

1. Add your own `app/android/app/google-services.json` from Firebase.
2. Copy `app/src/config.local.example.ts` to `config.local.ts` and set `API_BASE_URL` to your HTTPS backend address.
3. Run:

```powershell
cd app
npm ci
npm start                      # keep running
# in a second terminal, inside app/
npm run build:android
adb install -r android\app\build\outputs\apk\debug\app-debug.apk
adb reverse tcp:8081 tcp:8081
```

Push delivery needs a Firebase service account: see [`docs/PUSH_DELIVERY.md`](docs/PUSH_DELIVERY.md).

## 🧪 Checks

```powershell
ruff check .
mypy
pytest
cd app
npm test -- --runInBand
npm run typecheck
npm run lint
```

## 📦 Release builds

Signed with an owner-held key kept outside the repository. See [`docs/RELEASE.md`](docs/RELEASE.md).

## 📚 Docs

- [Requirements (SRS)](docs/SRS.md), the governing specification
- [Runbook](docs/RUNBOOK.md)
- [API security](docs/API_SECURITY.md)
- [Backup and restore](docs/BACKUP_RESTORE.md)
- [Known gaps](docs/KNOWN_GAPS.md)
- [Roadmap](docs/ROADMAP.md)
- [Model service](docs/MODEL_SERVICE.md) (local AI endpoint, prompt tuning, deterministic `try`/`compare`/`realcheck`, v2 resumable state and privacy boundary)

## 🔒 Never commit

`.env`, `google-services.json`, `config.local.ts`, service account files, keystores or real roster data.
