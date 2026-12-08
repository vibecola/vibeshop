-- Специалисты: is_published управляется самим специалистом
-- DEFAULT TRUE — существующие записи остаются видимыми
ALTER TABLE mydb.specialists
    ADD COLUMN IF NOT EXISTS is_published BOOLEAN NOT NULL DEFAULT TRUE;

-- Компании: is_published управляется владельцем компании
ALTER TABLE mydb.companies
    ADD COLUMN IF NOT EXISTS is_published BOOLEAN NOT NULL DEFAULT TRUE;

-- Существующие записи с is_active=false (созданные при онбординге) нужно скрыть:
-- Онбординг-записи имеют full_name='' или name='' — скрываем их
UPDATE mydb.specialists SET is_published = FALSE WHERE full_name = '';
UPDATE mydb.companies    SET is_published = FALSE WHERE name = '';
