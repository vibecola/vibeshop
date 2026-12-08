-- Добавляем поля верификации в categories для поддержки предложений от компаний.
-- is_verified DEFAULT TRUE — все существующие категории считаются верифицированными.

ALTER TABLE mydb.categories
    ADD COLUMN is_verified BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN suggested_by_company_id INTEGER REFERENCES mydb.companies(id) ON DELETE SET NULL,
    ADD COLUMN verified_by_user_id INTEGER REFERENCES mydb.users(id) ON DELETE SET NULL,
    ADD COLUMN verified_at TIMESTAMPTZ;

-- Индекс для быстрой выборки неверифицированных категорий
CREATE INDEX idx_categories_is_verified ON mydb.categories (is_verified) WHERE is_verified = FALSE;

-- Индекс для выборки предложений конкретной компании
CREATE INDEX idx_categories_suggested_by ON mydb.categories (suggested_by_company_id) WHERE suggested_by_company_id IS NOT NULL;
