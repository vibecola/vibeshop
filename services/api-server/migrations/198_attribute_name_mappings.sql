-- Соответствия «имя поставщика → наша характеристика» (NEC-590).
--
-- Миграция 197 склеила регистр и пробелы, но товары всё равно сидят на именах
-- поставщиков: «Ширина, мм» (6577 товаров), «Ширина (см)», «Ширина, см» — при
-- нашей «Ширине» в миллиметрах на 98 товарах. Очередь значений (NEC-591)
-- строится только по характеристикам из наборов категорий, поэтому значения
-- под чужими именами в разбор не попадают вообще, а 28 из 85 важных
-- характеристик не имеют ни одного значения.
--
-- Решение об имени принимается один раз — нейронкой или человеком — и дальше
-- применяется при каждой записи, раньше разрешения значения: следующий фид
-- «Ширина (см)» отдельной характеристикой уже не заведёт. Ключ —
-- mydb.attr_value_key, одно соответствие на весь каталог.

-- Число из строки значения: «45», «45,5», «-10». Всё остальное («45-60»,
-- «45x30», «около 40») — не число, NULL.
CREATE OR REPLACE FUNCTION mydb.attr_numeric(v text) RETURNS numeric
    LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE
    AS $$ SELECT CASE WHEN btrim(v) ~ '^[+-]?\d{1,15}([.,]\d{1,6})?$'
                      THEN replace(btrim(v), ',', '.')::numeric END $$;

-- Значение в единице нашей характеристики: «45» из «Ширина (см)» при множителе
-- 10 — «450». Единица источника, дописанная к самому значению («45 см»),
-- отбрасывается. NULL — пересчитать нельзя: значение не число.
CREATE OR REPLACE FUNCTION mydb.attr_convert_value(v text, factor numeric, source_unit text) RETURNS text
    LANGUAGE sql IMMUTABLE PARALLEL SAFE
    AS $$
    SELECT trim_scale(mydb.attr_numeric(
               CASE WHEN coalesce(source_unit, '') <> ''
                     AND right(lower(btrim(v)), length(source_unit)) = lower(source_unit)
                    THEN left(btrim(v), length(btrim(v)) - length(source_unit))
                    ELSE v
               END) * factor)::text
    $$;

CREATE TABLE IF NOT EXISTS mydb.attribute_name_mappings (
    id            serial PRIMARY KEY,
    raw_key       text    NOT NULL UNIQUE,
    -- Как имя было написано, когда о нём решали: для экрана и для отмены.
    raw_name      text    NOT NULL,
    -- map: это наша характеристика attribute_id; keep: отдельное свойство,
    -- сводить нельзя («Цвет арматуры» — не «Цвет»); skip: нейронка не уверена,
    -- решает человек, а до решения имя пишется как есть.
    action        text    NOT NULL CHECK (action IN ('map', 'keep', 'skip')),
    attribute_id  integer REFERENCES mydb.attributes(id) ON DELETE CASCADE,
    -- Во сколько раз число источника меньше числа в нашей единице: «см» при
    -- наших «мм» — 10. Значение, которое при множителе не 1 не пересчитывается
    -- («45-60»), под нашу характеристику не идёт: сантиметры с миллиметрами в
    -- одной характеристике хуже, чем значение под именем поставщика.
    factor        numeric NOT NULL DEFAULT 1 CHECK (factor > 0),
    source_unit   text,
    decided_by    text    NOT NULL CHECK (decided_by IN ('mechanic', 'ai', 'human')),
    -- Что сделало применение задним числом: удалённая характеристика, её
    -- значения со связями товаров, добавленные связи. Этого хватает для отмены.
    undo          jsonb,
    product_count integer NOT NULL DEFAULT 0,
    created_at    timestamptz NOT NULL DEFAULT now(),
    CHECK ((action = 'map') = (attribute_id IS NOT NULL))
);

CREATE INDEX IF NOT EXISTS idx_attribute_name_mappings_attribute
    ON mydb.attribute_name_mappings (attribute_id) WHERE attribute_id IS NOT NULL;

COMMENT ON TABLE mydb.attribute_name_mappings IS
    'Соответствия имён характеристик поставщиков нашим (NEC-590): применяются при записи импортом и кабинетом раньше разрешения значения';

-- Число у значений числовых характеристик. Колонка была пуста у всех значений;
-- с пересчётом единиц она заполняется при записи, а здесь — у того, что уже
-- лежит (нужно типизированным фильтрам, NEC-452).
UPDATE mydb.attribute_values av
   SET numeric_value = mydb.attr_numeric(av.display_value)
  FROM mydb.attributes a
 WHERE a.id = av.attribute_id
   AND a.value_type = 'number'
   AND av.numeric_value IS NULL
   AND mydb.attr_numeric(av.display_value) IS NOT NULL;
