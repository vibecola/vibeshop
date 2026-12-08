BEGIN;

CREATE TABLE IF NOT EXISTS mydb.ai_photo_styles (
    id          SERIAL PRIMARY KEY,
    name        VARCHAR(100) NOT NULL UNIQUE,
    slug        VARCHAR(100) NOT NULL UNIQUE,
    sort_order  INT NOT NULL DEFAULT 0,
    is_active   BOOLEAN NOT NULL DEFAULT TRUE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO mydb.ai_photo_styles (name, slug, sort_order) VALUES
    ('Минимализм', 'minimalism', 10),
    ('Современный', 'modern', 20),
    ('Скандинавский', 'scandinavian', 30),
    ('Лофт', 'loft', 40),
    ('Классика', 'classic', 50),
    ('Неоклассика', 'neoclassic', 60),
    ('Хай-тек', 'high-tech', 70)
ON CONFLICT (slug) DO NOTHING;

CREATE TABLE IF NOT EXISTS customer.ai_photo_generation_requests (
    id                BIGSERIAL PRIMARY KEY,
    oauth_account_id  BIGINT NOT NULL REFERENCES customer.oauth_accounts(id) ON DELETE CASCADE,
    mode              VARCHAR(32) NOT NULL,
    room_id           INT REFERENCES mydb.rooms(id),
    building_type     VARCHAR(255),
    style_id          INT NOT NULL REFERENCES mydb.ai_photo_styles(id),
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT ai_photo_generation_requests_mode_check
        CHECK (mode IN ('interior', 'architecture')),
    CONSTRAINT ai_photo_generation_requests_mode_payload_check
        CHECK (
            (mode = 'interior' AND room_id IS NOT NULL AND building_type IS NULL)
            OR
            (mode = 'architecture' AND room_id IS NULL AND building_type IS NOT NULL)
        )
);

CREATE INDEX IF NOT EXISTS idx_ai_photo_generation_requests_oauth_account_id
    ON customer.ai_photo_generation_requests(oauth_account_id);

CREATE INDEX IF NOT EXISTS idx_ai_photo_generation_requests_created_at
    ON customer.ai_photo_generation_requests(created_at DESC);

CREATE TABLE IF NOT EXISTS customer.ai_photo_generation_request_products (
    request_id  BIGINT NOT NULL REFERENCES customer.ai_photo_generation_requests(id) ON DELETE CASCADE,
    product_id  INT NOT NULL REFERENCES mydb.products(id) ON DELETE CASCADE,
    PRIMARY KEY (request_id, product_id)
);

CREATE INDEX IF NOT EXISTS idx_ai_photo_generation_request_products_product_id
    ON customer.ai_photo_generation_request_products(product_id);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ai_readonly') THEN
        GRANT SELECT ON mydb.ai_photo_styles TO ai_readonly;
        GRANT SELECT ON customer.ai_photo_generation_requests TO ai_readonly;
        GRANT SELECT ON customer.ai_photo_generation_request_products TO ai_readonly;
        GRANT USAGE, SELECT ON SEQUENCE mydb.ai_photo_styles_id_seq TO ai_readonly;
        GRANT USAGE, SELECT ON SEQUENCE customer.ai_photo_generation_requests_id_seq
            TO ai_readonly;
    END IF;
END $$;

COMMIT;
