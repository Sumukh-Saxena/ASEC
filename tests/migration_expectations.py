"""Shared assertions derived from the checked-in migration sequence."""

from backend.db.migrations import MIGRATIONS_DIR

LATEST_MIGRATION_VERSION = max(
    int(path.name.split("_", 1)[0]) for path in MIGRATIONS_DIR.glob("*.sql")
)
