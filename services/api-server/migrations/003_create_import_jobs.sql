CREATE TABLE IF NOT EXISTS mydb.import_jobs (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id    INT NOT NULL REFERENCES mydb.companies(id),
    status        TEXT NOT NULL DEFAULT 'pending',
    progress      SMALLINT NOT NULL DEFAULT 0,
    phase         TEXT,
    stats         JSONB,
    error_text    TEXT,
    file_path     TEXT NOT NULL,
    importer_slug TEXT NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    started_at    TIMESTAMPTZ,
    finished_at   TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_import_jobs_company ON mydb.import_jobs(company_id, created_at DESC);