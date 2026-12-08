-- 124: идентичность города — fias_id, регион, вес сортировки
--
-- В mydb.cities единственным содержательным полем было имя, а оно не уникально:
-- три «Советск», два «Киров» и ещё 17 пар тёзок. Различить их нечем — ни в
-- пикере города у пользователя, ни при заливке координат.
--
-- Даём городу настоящий ключ из ФИАС/ГАР (его отдаёт DaData как city_fias_id) плюс
-- регион для показа и sort_weight — динамическое число для сортировки пикера.
-- Синтетический cities.id и все ссылки на него (city_company, city_specialist,
-- company_branches, company_phones) остаются как есть — миграция чисто аддитивна.
--
-- fias_id/region заполняются скриптом scripts/fill_city_coords.py; sort_weight —
-- периодической задачей из сигналов приложения (число пользователей в городе и т.п.).

-- Идемпотентно (IF NOT EXISTS) — миграцию могли частично накатить вручную во
-- время разработки; повторный прогон не должен падать.
ALTER TABLE mydb.cities ADD COLUMN IF NOT EXISTS fias_id     uuid;
ALTER TABLE mydb.cities ADD COLUMN IF NOT EXISTS region      varchar(120);
ALTER TABLE mydb.cities ADD COLUMN IF NOT EXISTS sort_weight integer NOT NULL DEFAULT 0;

-- Ранняя версия этой миграции добавляла population (статичное, DaData на тарифе
-- не отдаёт) — заменено на динамический sort_weight. Убираем, если осталось.
ALTER TABLE mydb.cities DROP COLUMN IF EXISTS population;

COMMENT ON COLUMN mydb.cities.fias_id     IS 'UUID города из ФИАС/ГАР (DaData city_fias_id) — устойчивый ключ, различает тёзок';
COMMENT ON COLUMN mydb.cities.region      IS 'Регион с типом («Кировская обл») — для показа и различения тёзок';
COMMENT ON COLUMN mydb.cities.sort_weight IS 'Вес для сортировки пикера (пересчитывается из активности: число пользователей в городе и т.п.). ORDER BY sort_weight DESC, name';

-- Один город из реестра = одна строка. Частичный индекс: пока fias_id не залит
-- (NULL), дубли по нему не проверяются, но два одинаковых fias_id не пройдут.
CREATE UNIQUE INDEX IF NOT EXISTS uq_cities_fias_id ON mydb.cities(fias_id) WHERE fias_id IS NOT NULL;
