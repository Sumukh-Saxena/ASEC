"""Generate public Android settings from a managed deployment profile."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from backend.config import FIREBASE_PROJECT_ID_KEY, load_fest_settings
from backend.db.identity import check_profile_database, read_identity
from backend.deployment import ANDROID_TEST_API_URL, ENVIRONMENT_TESTING, DeploymentProfile
from backend.lifecycle import verify_profile_database


def export_android_config(profile: DeploymentProfile, destination: Path) -> None:
    testing = profile.environment == ENVIRONMENT_TESTING
    api_url = load_fest_settings(profile.config).public_base_url
    settings: dict[str, object] = {"apiBaseUrl": api_url, "testing": testing}
    if testing:
        if not profile.dev_login or api_url != ANDROID_TEST_API_URL:
            raise ValueError("Android testing requires localhost:8765 and managed dev login")
        verify_profile_database(profile.config, profile.database_path)
        with closing(sqlite3.connect(profile.database_path.as_uri() + "?mode=ro", uri=True)) as db:
            check_profile_database(profile, read_identity(db))
            rows = db.execute(
                "SELECT p.roll_number, p.name, p.role, v.name"
                " FROM person p LEFT JOIN person_vertical pv ON pv.person_id = p.id"
                " LEFT JOIN vertical v ON v.id = pv.vertical_id"
                " WHERE p.active = 1 AND lower(p.roll_number) LIKE 'fake-%'"
                " ORDER BY p.role, v.name, p.name"
            ).fetchall()
        identities: dict[str, tuple[str, str, list[str]]] = {}
        for roll_number, name, role, vertical in rows:
            record = identities.setdefault(roll_number, (name, role, []))
            if vertical is not None:
                record[2].append(vertical)
        settings["identities"] = [
            {"rollNumber": roll, "name": name, "role": role, "verticals": verticals}
            for roll, (name, role, verticals) in identities.items()
        ]
        settings["festivalName"] = profile.festival_name
        settings["festivalId"] = profile.festival_id
    else:
        settings["firebaseProjectId"] = profile.config.get(FIREBASE_PROJECT_ID_KEY)
        settings["googleWebClientId"] = profile.google_web_client_id
        settings["googleServicesPath"] = str(profile.android_firebase_path)

    with destination.open("x", encoding="utf-8", newline="\n") as exported:
        json.dump(settings, exported, indent=2)
        exported.write("\n")
