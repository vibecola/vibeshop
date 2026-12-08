-- Collection-scoped Typesense synonym sets.
-- The authoritative side is selected explicitly for each synchronization request.
CREATE TABLE mydb.typesense_synonyms (
    collection  text NOT NULL,
    name        text NOT NULL,
    value       jsonb NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now(),
    updated_by  bigint,
    PRIMARY KEY (collection, name),
    CONSTRAINT typesense_synonyms_value_object
        CHECK (jsonb_typeof(value) = 'object')
);
