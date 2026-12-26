# ASEC architecture

ASEC is deployed by IIT Jodhpur for one active festival edition per installation. Each edition has an independent managed profile and SQLite database. The backend owns authentication, authorization, tasks, history and notifications. The Android app calls only the backend API.

## Runtime topology

```mermaid
flowchart LR
  App[Android app] -->|HTTPS in deployed environments| API[Backend API]
  Discord[Discord] --> Worker[Ingestion worker]
  Worker --> DB[(Edition SQLite database)]
  API --> DB
  Delivery[Delivery process] --> DB
  Delivery --> FCM[Firebase Cloud Messaging]
  API --> Firebase[Firebase Auth verification]
  API -. optional OAuth and slash command .-> Discord
```

Each festival has a separate database, profile, roster and operational data. Firebase configuration may be shared across editions when project, package, OAuth client and API settings match; profile references and credentials remain external to the repository. Discord OAuth linking and `/task` are optional integrations. Google Sign-In is the active sign-in path.

## Backend and app

The Python backend uses SQLite and versioned migrations. `backend/api/` exposes the contract in [api/openapi.json](api/openapi.json). Domain services enforce permissions and state transitions. Separate API and delivery processes share the selected database; the ingestion/model pipeline remains dormant in normal deployment. The React Native Android app holds presentation and session state and has no direct Discord or AI connection.

The roster contains Admin, Head, AH, Volunteer, FC and FCO roles. Managers and membership are vertical-scoped. Volunteer membership is dynamic and managed by AHs within their vertical. See [Authorization](AUTHORIZATION.md).

## Notifications and AI

The backend stages notification records; the delivery process sends configured provider notifications. The single-phone sandbox uses simulated delivery and does not contact FCM. The AI code and model-service interfaces remain in the repository, but ordinary deployment does not start or configure them. Any future activation must preserve the SRS boundary: AI proposes; backend validates and owns authoritative state; a human reviews proposals.

## Security boundaries

Deployed production and staging use HTTPS. The owner-approved exception allows only Android debug over `http://localhost:8765` through ADB reverse for an explicitly testing profile with a verified synthetic database and loopback-only backend. Release builds exclude the exception and identity selector. See [DECISIONS.md](DECISIONS.md) and [Deployment](DEPLOYMENT.md).

## Source layout

| Path | Purpose |
|---|---|
| `backend/` | API, domain services, managed deployment, migrations and CLI |
| `app/` | Android React Native client |
| `deploy/` | Example profiles and service templates |
| `tests/`, `app/__tests__/` | Backend and app verification |
| `docs/SRS.md` | Governing requirements baseline |
| `docs/DECISIONS.md` | Approved owner decisions |\n
## Canonical work and coordination

One SQLite task owns the description, creator, approval state and cancellation state. Direct assignee records own agreement and work status. Delegation records keep the same task ID, root assignment and optional parent delegation. The backend changes assignments, append-only history and notification outbox rows together. Completion of a child leaves parent accountability in place until its assignee explicitly completes their own work. Migration 0053 converts legacy festival work and its history references in an atomic rebuild. The festival compatibility endpoints call the shared creation and lifecycle services.

The directory uses per-vertical memberships and reports-to edges. The app renders task-first person detail from a scope-filtered backend read model. Only an explicit authorized escalation exposes the cross-vertical approval intervention to an FCO.
