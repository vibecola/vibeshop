-- migrations/008_create_specialist_favorites.sql

CREATE TABLE mydb.specialist_favorites (
    id          BIGSERIAL PRIMARY KEY,
    specialist_id BIGINT NOT NULL REFERENCES mydb.specialists(id) ON DELETE CASCADE,
    product_id  BIGINT NOT NULL REFERENCES mydb.products(id) ON DELETE CASCADE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (specialist_id, product_id)
);

CREATE INDEX idx_specialist_favorites_specialist_id
    ON mydb.specialist_favorites (specialist_id);
