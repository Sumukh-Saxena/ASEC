-- Persistent deployment identity metadata (Slice B).
-- One row identifies the festival edition this database belongs to, the
-- deployment environment, and whether its data is real or synthetic. It is
-- preserved by SQLite backups/restores so a profile/database mismatch is
-- refused before serving or delivery. A fresh migrated database has no row
-- until db-init (or legacy adoption after a verified backup) writes one.
CREATE TABLE deployment_identity (
    id           INTEGER PRIMARY KEY CHECK (id = 1),
    edition_id   TEXT NOT NULL,
    environment  TEXT NOT NULL CHECK (environment IN ('production', 'testing')),
    provenance   TEXT NOT NULL CHECK (provenance IN ('real', 'synthetic')),
    instance_id  TEXT NOT NULL,
    created_at   TEXT NOT NULL,
    CHECK (length(trim(edition_id)) > 0),
    CHECK (length(trim(instance_id)) > 0),
    CHECK (length(trim(created_at)) > 0),
    CHECK (
        (environment = 'production' AND provenance = 'real')
        OR (environment = 'testing' AND provenance = 'synthetic')
    )
);
