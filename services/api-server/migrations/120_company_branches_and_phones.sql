-- 119: филиалы (точки) и телефоны компании с привязкой к городу/филиалу
--
-- Крупные компании работают в нескольких городах. Вводим:
--   * company_branches — точки/филиалы (адрес + гео + опц. название), город nullable
--   * company_phones   — телефоны трёх уровней: филиал / город / компания, с подписью name
-- Старый одиночный адрес компании переносим в первичный филиал и дропаем колонки.
-- Старые телефоны из company_contacts переносим в company_phones уровня компании
-- (name сохраняется, value обрезается до 30 символов).

-- --- Филиалы (точки) ---
CREATE TABLE mydb.company_branches (
    id          SERIAL PRIMARY KEY,
    company_id  INTEGER NOT NULL REFERENCES mydb.companies(id) ON DELETE CASCADE,
    city_id     INTEGER REFERENCES mydb.cities(id) ON DELETE SET NULL,  -- NULL для «по всей России»
    name        VARCHAR(100),                                            -- опц. «Главный офис»
    address     VARCHAR(500) NOT NULL,
    address_geo geography(Point, 4326),
    is_primary  BOOLEAN NOT NULL DEFAULT false,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_company_branches_company_id ON mydb.company_branches(company_id);
CREATE INDEX idx_company_branches_geo ON mydb.company_branches USING GIST(address_geo);
-- Не более одного первичного филиала на компанию
CREATE UNIQUE INDEX uq_company_branches_primary ON mydb.company_branches(company_id) WHERE is_primary;

-- --- Телефоны ---
CREATE TABLE mydb.company_phones (
    id         SERIAL PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES mydb.companies(id) ON DELETE CASCADE,
    name       VARCHAR(100),                                                    -- опц. подпись («Отдел продаж»)
    value      VARCHAR(30) NOT NULL,
    branch_id  INTEGER REFERENCES mydb.company_branches(id) ON DELETE CASCADE,  -- уровень «филиал»
    city_id    INTEGER REFERENCES mydb.cities(id) ON DELETE SET NULL,           -- уровень «город»
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- максимум один уровень привязки; оба NULL = уровень «компания»
    CONSTRAINT chk_company_phones_one_level CHECK (branch_id IS NULL OR city_id IS NULL)
);
CREATE INDEX idx_company_phones_company_id ON mydb.company_phones(company_id);
CREATE INDEX idx_company_phones_branch_id ON mydb.company_phones(branch_id);

-- --- Перенос существующего одиночного адреса -> первичный филиал ---
INSERT INTO mydb.company_branches (company_id, address, address_geo, is_primary)
SELECT id, address, address_geo, true
FROM mydb.companies
WHERE address IS NOT NULL AND address <> '';

-- --- Перенос существующих телефонов из контактов -> телефоны уровня компании ---
-- Подпись (name) сохраняем; value обрезаем до 30 символов (в контактах VARCHAR(255)).
-- Паттерны: «телефон»/«phone», WhatsApp-варианты, «мобильн…»,
-- а также короткие «тел»/«моб» с не-буквой после (чтобы не задеть «Телеграм»).
INSERT INTO mydb.company_phones (company_id, name, value)
SELECT company_id, name, LEFT(TRIM(value), 30)
FROM mydb.company_contacts
WHERE TRIM(value) <> ''
  AND (
       name ILIKE '%телефон%' OR name ILIKE '%phone%'
    OR name ILIKE '%whatsapp%' OR name ILIKE '%ватсап%' OR name ILIKE '%вотсап%'
    OR name ILIKE '%мобильн%'
    OR name ~* '^\s*(тел|моб)([^а-яёa-z].*)?$'
  );

DELETE FROM mydb.company_contacts
WHERE name ILIKE '%телефон%' OR name ILIKE '%phone%'
   OR name ILIKE '%whatsapp%' OR name ILIKE '%ватсап%' OR name ILIKE '%вотсап%'
   OR name ILIKE '%мобильн%'
   OR name ~* '^\s*(тел|моб)([^а-яёa-z].*)?$';

-- --- Удаляем старые колонки адреса компании ---
DROP INDEX IF EXISTS mydb.idx_companies_address_geo;
ALTER TABLE mydb.companies DROP COLUMN IF EXISTS address;
ALTER TABLE mydb.companies DROP COLUMN IF EXISTS address_geo;
