-- Соответствия «сырое написание → канон» для значений характеристик (NEC-591).
--
-- Поставщик пишет «краасный», «Хром;белый», «Колеруется в любой цвет». Решение
-- о каждом таком написании принимается один раз — нейронкой или человеком — и
-- дальше применяется всегда: при записи импортом и кабинетом значение ищется
-- здесь раньше всего, поэтому следующий фид «краасный» уже не вернёт. Ключ —
-- mydb.attr_value_key (миграция 182), и «Краасный» с «краасный» — одно
-- соответствие. Одно на весь каталог, без компании: «красный» — общий язык,
-- в отличие от папки поставщика.
--
-- Дизайн: docs/plans/2026-09-23-attribute-value-normalization-design.md.
CREATE TABLE IF NOT EXISTS mydb.attribute_value_mappings (
    id                  serial PRIMARY KEY,
    attribute_id        integer NOT NULL REFERENCES mydb.attributes(id) ON DELETE CASCADE,
    raw_key             text    NOT NULL,
    -- map: свести к canonical_value_ids; not_value: это не значение («Любой»,
    -- «Без покрытия») — у товара его быть не должно; skip: нейронка не
    -- уверена, решает человек, а до решения значение пишется как есть.
    action              text    NOT NULL CHECK (action IN ('map', 'not_value', 'skip')),
    -- Без FK: значения могут быть и другой характеристики («Колеруется…» у
    -- Цвета → «Колеровка: Да»). Мёртвый id при разрешении пропускается.
    canonical_value_ids integer[] NOT NULL DEFAULT '{}',
    decided_by          text    NOT NULL CHECK (decided_by IN ('mechanic', 'ai', 'human')),
    -- Товары, которые перевесило применение задним числом: этого хватает,
    -- чтобы решение отменить.
    product_ids         integer[] NOT NULL DEFAULT '{}',
    created_at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (attribute_id, raw_key),
    CHECK (action <> 'map' OR cardinality(canonical_value_ids) > 0)
);

COMMENT ON TABLE mydb.attribute_value_mappings IS
    'Соответствия сырых написаний значений характеристик канону (NEC-591): применяются при записи импортом и кабинетом';

-- Чья связь товара со значением. 'import' — пришла из фида или кабинета и
-- заменяется ими целиком; 'enrichment' — дописана нейронкой (например, из
-- описания), фид её не видит и при замене набора не стирает.
ALTER TABLE mydb.product_attributes
    ADD COLUMN IF NOT EXISTS source text NOT NULL DEFAULT 'import'
        CHECK (source IN ('import', 'enrichment'));
