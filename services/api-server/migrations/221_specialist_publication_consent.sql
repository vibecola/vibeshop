BEGIN;

ALTER TABLE mydb.specialists
    ALTER COLUMN is_published SET DEFAULT FALSE,
    ADD COLUMN publication_consent_version TEXT,
    ADD COLUMN publication_consented_at TIMESTAMPTZ;

COMMIT;
