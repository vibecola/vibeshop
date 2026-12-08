BEGIN;

-- NEC-368: цена генерации фото хранится в БД и управляется администрацией.
-- Таблица-синглтон: единственная строка (id = 1) с актуальной ценой одной
-- генерации фото (в тех же условных кредитах, что и баланс аккаунта).
CREATE TABLE IF NOT EXISTS ai.photo_generation_pricing (
    id          SMALLINT PRIMARY KEY DEFAULT 1,
    price       INTEGER NOT NULL CHECK (price >= 0),
    updated_by  BIGINT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT photo_generation_pricing_singleton CHECK (id = 1)
);

-- Стартовая цена совпадает с прежним статичным значением settings.PHOTO_GENERATION_COST.
INSERT INTO ai.photo_generation_pricing (id, price)
VALUES (1, 20)
ON CONFLICT (id) DO NOTHING;

-- Опциональный текстовый промпт пользователя (вариант «фото + текст»).
ALTER TABLE customer.photo_generation_jobs
    ADD COLUMN IF NOT EXISTS prompt TEXT;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ai_readonly') THEN
        GRANT SELECT ON ai.photo_generation_pricing TO ai_readonly;
    END IF;
END $$;

COMMIT;
