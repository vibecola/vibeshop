BEGIN;

CREATE SCHEMA IF NOT EXISTS ai;

DROP TABLE IF EXISTS customer.ai_photo_generation_request_products;
DROP TABLE IF EXISTS customer.ai_photo_generation_requests;

ALTER TABLE IF EXISTS mydb.ai_photo_styles SET SCHEMA ai;
ALTER TABLE IF EXISTS ai.ai_photo_styles RENAME TO photo_styles;

ALTER TABLE IF EXISTS mydb.ai_building_types SET SCHEMA ai;
ALTER TABLE IF EXISTS ai.ai_building_types RENAME TO building_types;

ALTER TABLE customer.oauth_accounts
    ADD COLUMN IF NOT EXISTS balance BIGINT NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS reserved_balance BIGINT NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS version BIGINT NOT NULL DEFAULT 0;

CREATE TABLE IF NOT EXISTS customer.transactions (
    id              BIGSERIAL PRIMARY KEY,
    idempotency_key TEXT NOT NULL UNIQUE,
    account_id      BIGINT NOT NULL REFERENCES customer.oauth_accounts(id) ON DELETE CASCADE,
    amount          BIGINT NOT NULL,
    type            TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'pending',
    description     TEXT,
    meta            JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT transactions_valid_type
        CHECK (type IN ('debit', 'credit')),
    CONSTRAINT transactions_valid_status
        CHECK (status IN ('pending', 'completed', 'failed', 'reversed'))
);

CREATE INDEX IF NOT EXISTS idx_transactions_account
    ON customer.transactions(account_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_transactions_idempotency
    ON customer.transactions(idempotency_key);

CREATE TABLE IF NOT EXISTS customer.photo_folders (
    id          BIGSERIAL PRIMARY KEY,
    account_id  BIGINT NOT NULL REFERENCES customer.oauth_accounts(id) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    sort_order  INT NOT NULL DEFAULT 0,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    deleted_at  TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_photo_folders_account
    ON customer.photo_folders(account_id, sort_order, id)
    WHERE deleted_at IS NULL;

CREATE UNIQUE INDEX IF NOT EXISTS ux_photo_folders_account_name_active
    ON customer.photo_folders(account_id, lower(name))
    WHERE deleted_at IS NULL;

CREATE TABLE IF NOT EXISTS customer.photo_generation_jobs (
    id                     BIGSERIAL PRIMARY KEY,
    idempotency_key        TEXT NOT NULL UNIQUE,
    account_id             BIGINT NOT NULL REFERENCES customer.oauth_accounts(id) ON DELETE CASCADE,
    transaction_id         BIGINT REFERENCES customer.transactions(id) ON DELETE SET NULL,
    folder_id              BIGINT REFERENCES customer.photo_folders(id) ON DELETE SET NULL,
    mode                   TEXT NOT NULL,
    room_id                INT REFERENCES mydb.rooms(id),
    building_type_id       INT REFERENCES ai.building_types(id),
    style_id               INT NOT NULL REFERENCES ai.photo_styles(id),
    status                 TEXT NOT NULL DEFAULT 'pending',
    provider               TEXT,
    provider_request_id    TEXT,
    provider_status        TEXT,
    placeholder_source_url TEXT,
    error_message          TEXT,
    cost_amount            BIGINT NOT NULL DEFAULT 0,
    meta                   JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at             TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    started_at             TIMESTAMPTZ,
    completed_at           TIMESTAMPTZ,
    CONSTRAINT photo_generation_jobs_mode_check
        CHECK (mode IN ('interior', 'architecture')),
    CONSTRAINT photo_generation_jobs_status_check
        CHECK (status IN ('pending', 'processing', 'completed', 'failed')),
    CONSTRAINT photo_generation_jobs_mode_payload_check
        CHECK (
            (mode = 'interior' AND room_id IS NOT NULL AND building_type_id IS NULL)
            OR
            (mode = 'architecture' AND room_id IS NULL AND building_type_id IS NOT NULL)
        )
);

CREATE INDEX IF NOT EXISTS idx_photo_generation_jobs_account_created
    ON customer.photo_generation_jobs(account_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_photo_generation_jobs_status_created
    ON customer.photo_generation_jobs(status, created_at)
    WHERE status IN ('pending', 'processing');

CREATE UNIQUE INDEX IF NOT EXISTS ux_photo_generation_jobs_provider_request
    ON customer.photo_generation_jobs(provider, provider_request_id)
    WHERE provider IS NOT NULL AND provider_request_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS customer.photo_generation_job_products (
    generation_job_id BIGINT NOT NULL REFERENCES customer.photo_generation_jobs(id) ON DELETE CASCADE,
    product_id        INT NOT NULL REFERENCES mydb.products(id) ON DELETE CASCADE,
    PRIMARY KEY (generation_job_id, product_id)
);

CREATE INDEX IF NOT EXISTS idx_photo_generation_job_products_product
    ON customer.photo_generation_job_products(product_id);

CREATE TABLE IF NOT EXISTS customer.generated_photos (
    id                BIGSERIAL PRIMARY KEY,
    account_id        BIGINT NOT NULL REFERENCES customer.oauth_accounts(id) ON DELETE CASCADE,
    generation_job_id BIGINT NOT NULL REFERENCES customer.photo_generation_jobs(id) ON DELETE CASCADE,
    folder_id         BIGINT REFERENCES customer.photo_folders(id) ON DELETE SET NULL,
    image_url         TEXT NOT NULL,
    thumbnail_url     TEXT,
    source_url        TEXT,
    mime_type         TEXT,
    provider_asset_id TEXT,
    sort_order        INT NOT NULL DEFAULT 0,
    meta              JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    deleted_at        TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_generated_photos_account_created
    ON customer.generated_photos(account_id, created_at DESC)
    WHERE deleted_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_generated_photos_folder_sort
    ON customer.generated_photos(folder_id, sort_order, id)
    WHERE deleted_at IS NULL;

CREATE UNIQUE INDEX IF NOT EXISTS ux_generated_photos_generation_job
    ON customer.generated_photos(generation_job_id)
    WHERE deleted_at IS NULL;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ai_readonly') THEN
        GRANT USAGE ON SCHEMA ai TO ai_readonly;
        GRANT SELECT ON ai.photo_styles TO ai_readonly;
        GRANT SELECT ON ai.building_types TO ai_readonly;
        GRANT SELECT ON customer.photo_generation_jobs TO ai_readonly;
        GRANT SELECT ON customer.photo_generation_job_products TO ai_readonly;
        GRANT SELECT ON customer.generated_photos TO ai_readonly;
    END IF;
END $$;

COMMIT;
