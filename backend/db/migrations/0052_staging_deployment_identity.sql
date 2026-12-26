ALTER TABLE deployment_identity RENAME TO deployment_identity_previous;

CREATE TABLE deployment_identity (
    id           INTEGER PRIMARY KEY CHECK (id = 1),
    edition_id   TEXT NOT NULL CHECK (length(trim(edition_id)) > 0),
    environment  TEXT NOT NULL CHECK (environment IN ('production', 'staging', 'testing')),
    provenance   TEXT NOT NULL CHECK (provenance IN ('real', 'synthetic')),
    instance_id  TEXT NOT NULL CHECK (length(trim(instance_id)) > 0),
    created_at   TEXT NOT NULL CHECK (length(trim(created_at)) > 0),
    CHECK (
        (environment IN ('production', 'staging') AND provenance = 'real')
        OR (environment = 'testing' AND provenance = 'synthetic')
    )
);

INSERT INTO deployment_identity (id, edition_id, environment, provenance, instance_id, created_at)
SELECT id, edition_id, environment, provenance, instance_id, created_at
FROM deployment_identity_previous;

DROP TABLE deployment_identity_previous;
