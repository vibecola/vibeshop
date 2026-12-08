-- Услуга как отдельная страница: фото, условия цены, сроки, где работают,
-- гарантия, что входит и как проходит.
--
-- 184 завела услугу строкой в списке профиля: название, формат цены и
-- описание на 600 символов. Покупателю этого мало — «ремонт под ключ» выбирают
-- по фото работ, срокам и гарантии, а «выезд дизайнера» — по тому, что он
-- привезёт и сколько стоит выезд за МКАД. Каждый из этих вопросов получает своё
-- поле, чтобы приложение показало его одной строкой со значком, а не искало в
-- свободном тексте.
--
-- Фото — `jsonb` в строке, а не таблица: их не больше восьми, читаются только
-- вместе с услугой, порядок — порядок в массиве. Адреса пишет только сервер
-- (загрузка — отдельной ручкой, в теле сохранения принимаются лишь свои
-- адреса из папки company-services/).
--
-- Дизайн: docs/plans/2026-09-25-company-services-design.md.
ALTER TABLE mydb.company_services
    ADD COLUMN IF NOT EXISTS images          jsonb NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS price_note      varchar(200),
    ADD COLUMN IF NOT EXISTS duration        varchar(80),
    ADD COLUMN IF NOT EXISTS lead_time       varchar(80),
    ADD COLUMN IF NOT EXISTS area            varchar(120),
    ADD COLUMN IF NOT EXISTS warranty_months smallint,
    ADD COLUMN IF NOT EXISTS included        text[] NOT NULL DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS steps           text[] NOT NULL DEFAULT '{}';

ALTER TABLE mydb.company_services
    DROP CONSTRAINT IF EXISTS company_services_images_check,
    DROP CONSTRAINT IF EXISTS company_services_warranty_check,
    DROP CONSTRAINT IF EXISTS company_services_included_check,
    DROP CONSTRAINT IF EXISTS company_services_steps_check;

ALTER TABLE mydb.company_services
    ADD CONSTRAINT company_services_images_check
        CHECK (jsonb_typeof(images) = 'array' AND jsonb_array_length(images) <= 8),
    ADD CONSTRAINT company_services_warranty_check
        CHECK (warranty_months IS NULL OR warranty_months BETWEEN 1 AND 120),
    ADD CONSTRAINT company_services_included_check
        CHECK (cardinality(included) <= 10),
    ADD CONSTRAINT company_services_steps_check
        CHECK (cardinality(steps) <= 8);
