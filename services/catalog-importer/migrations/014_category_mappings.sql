-- ============================================================
-- Migration: маппинг категорий поставщика → наши категории (по компаниям).
--   * category_mappings — ключ = нормализованный полный путь категории поставщика.
--     target_category_id NULL = ожидает ручного маппинга; задан = сопоставлено.
-- ============================================================

CREATE TABLE catalog_import.category_mappings (
    id                    BIGSERIAL PRIMARY KEY,
    company_id            BIGINT      NOT NULL,
    source_path_norm      TEXT        NOT NULL,  -- key: "мебель > диваны > угловые диваны"
    source_path_raw       TEXT        NOT NULL,  -- as supplier sent (for display)
    target_category_id    INTEGER     NULL,      -- NULL = pending, set = mapped
    last_seen_at          TIMESTAMPTZ NOT NULL,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (company_id, source_path_norm)
);

CREATE INDEX ON catalog_import.category_mappings (company_id, last_seen_at DESC)
    WHERE target_category_id IS NULL;
