BEGIN;

CREATE TABLE IF NOT EXISTS ai.before_after_photos (
    id                   BIGSERIAL PRIMARY KEY,
    before_image_url     TEXT NOT NULL,
    before_thumbnail_url TEXT,
    after_image_url      TEXT NOT NULL,
    after_thumbnail_url  TEXT,
    sort_order           INT NOT NULL DEFAULT 0,
    is_active            BOOLEAN NOT NULL DEFAULT TRUE,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    deleted_at           TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_before_after_photos_public
    ON ai.before_after_photos(sort_order, id)
    WHERE is_active = TRUE AND deleted_at IS NULL;

CREATE TABLE IF NOT EXISTS ai.photo_generation_presets (
    id                BIGSERIAL PRIMARY KEY,
    mode              TEXT NOT NULL,
    room_id           INT REFERENCES mydb.rooms(id),
    building_type_id  INT REFERENCES ai.building_types(id),
    style_id          INT NOT NULL REFERENCES ai.photo_styles(id),
    image_url         TEXT NOT NULL,
    thumbnail_url     TEXT,
    sort_order        INT NOT NULL DEFAULT 0,
    is_active         BOOLEAN NOT NULL DEFAULT TRUE,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    deleted_at        TIMESTAMPTZ,
    CONSTRAINT photo_generation_presets_mode_check
        CHECK (mode IN ('interior', 'architecture')),
    CONSTRAINT photo_generation_presets_mode_payload_check
        CHECK (
            (mode = 'interior' AND room_id IS NOT NULL AND building_type_id IS NULL)
            OR
            (mode = 'architecture' AND room_id IS NULL AND building_type_id IS NOT NULL)
        )
);

CREATE INDEX IF NOT EXISTS idx_photo_generation_presets_public
    ON ai.photo_generation_presets(mode, sort_order, id)
    WHERE is_active = TRUE AND deleted_at IS NULL;

COMMIT;
