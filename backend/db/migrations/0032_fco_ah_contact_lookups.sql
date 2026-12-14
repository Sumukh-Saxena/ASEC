-- 0032_fco_ah_contact_lookups.sql: audit each explicit FCO AH contact lookup.
-- Store the actor, selected vertical and time only; contact data is never copied.

CREATE TABLE fco_ah_contact_lookup (
    id INTEGER PRIMARY KEY,
    actor_person_id INTEGER NOT NULL
        REFERENCES person (id) ON DELETE RESTRICT,
    vertical_id INTEGER NOT NULL
        REFERENCES vertical (id) ON DELETE RESTRICT,
    looked_up_at TEXT NOT NULL CHECK (length(trim(looked_up_at)) > 0)
);

CREATE INDEX fco_ah_contact_lookup_actor_time
    ON fco_ah_contact_lookup (actor_person_id, looked_up_at);

CREATE INDEX fco_ah_contact_lookup_vertical_time
    ON fco_ah_contact_lookup (vertical_id, looked_up_at);
