BEGIN;

CREATE TABLE IF NOT EXISTS ai.photo_generation_project_placeholders (
    id            BIGSERIAL PRIMARY KEY,
    image_url     TEXT NOT NULL,
    thumbnail_url TEXT,
    sort_order    INT NOT NULL DEFAULT 0,
    is_active     BOOLEAN NOT NULL DEFAULT TRUE,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    deleted_at    TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_photo_generation_project_placeholders_public
    ON ai.photo_generation_project_placeholders(sort_order, id)
    WHERE is_active = TRUE AND deleted_at IS NULL;

COMMIT;
