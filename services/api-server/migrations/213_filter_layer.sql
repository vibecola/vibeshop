-- NEC-634. Слой фильтров по характеристикам.
--
-- Характеристики товара (product_attributes) — то, что прислал поставщик, и
-- карточка показывает их как есть. Фильтры строятся из отдельного слоя:
-- пересчёт (app/services/filter_layer) разбирает пары поставщика по словарям
-- (соответствия имён и значений, единицы компании, правила составных строк)
-- и пишет сюда значения НАШИХ характеристик. В карточку, кабинет, импорт и
-- выгрузку слой не попадает; читает его индексатор Typesense (поля f_*/fn_*),
-- когда включён переключатель filter_layer_settings.enabled.

-- Значения для фильтров: строка на значение (ширина «400, 600» — две строки).
CREATE TABLE IF NOT EXISTS mydb.product_filter_values (
    product_id          integer NOT NULL REFERENCES mydb.products(id) ON DELETE CASCADE,
    attribute_id        integer NOT NULL REFERENCES mydb.attributes(id) ON DELETE CASCADE,
    value_text          text    NOT NULL,
    value_num           numeric,
    -- Характеристика поставщика, из которой взято; NULL — правило по названию товара.
    source_attribute_id integer REFERENCES mydb.attributes(id) ON DELETE SET NULL,
    -- pair | compound | title:<ключ правила>
    rule                text    NOT NULL,
    PRIMARY KEY (product_id, attribute_id, value_text)
);
CREATE INDEX IF NOT EXISTS idx_product_filter_values_attribute ON mydb.product_filter_values (attribute_id);
CREATE INDEX IF NOT EXISTS idx_product_filter_values_source ON mydb.product_filter_values (source_attribute_id);

-- Неразобранное: пересчёт перезаполняет строки компании целиком.
CREATE TABLE IF NOT EXISTS mydb.filter_parse_queue (
    company_id          integer NOT NULL,
    source_attribute_id integer NOT NULL REFERENCES mydb.attributes(id) ON DELETE CASCADE,
    target_attribute_id integer REFERENCES mydb.attributes(id) ON DELETE CASCADE,
    raw_value           text    NOT NULL,
    reason              text    NOT NULL CHECK (reason IN
                            ('name_unknown', 'value_unknown', 'unit_unknown', 'not_number', 'compound_no_rule')),
    -- Значение со старым решением «не уверен» (skip): рассмотрено, ждёт человека.
    deferred            boolean NOT NULL DEFAULT false,
    products            integer NOT NULL,
    example_product_ids integer[] NOT NULL DEFAULT '{}',
    updated_at          timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (company_id, source_attribute_id, raw_value, reason)
);
CREATE INDEX IF NOT EXISTS idx_filter_parse_queue_reason ON mydb.filter_parse_queue (reason);
CREATE INDEX IF NOT EXISTS idx_filter_parse_queue_target ON mydb.filter_parse_queue (target_attribute_id);

-- Ответ компании «в этой моей характеристике — см/мм/м». Единицу длины не
-- угадываем: без единицы в значении, имени или здесь значение в фильтр не идёт.
CREATE TABLE IF NOT EXISTS mydb.company_attribute_units (
    company_id   integer NOT NULL,
    attribute_id integer NOT NULL REFERENCES mydb.attributes(id) ON DELETE CASCADE,
    unit         text    NOT NULL CHECK (unit IN ('мм', 'см', 'м')),
    decided_by   text    NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (company_id, attribute_id)
);

-- Составная строка («1219x184х2») → наши характеристики по порядку осей.
-- company_id NULL — для всех компаний с этим именем.
CREATE TABLE IF NOT EXISTS mydb.compound_attribute_rules (
    id                  serial PRIMARY KEY,
    source_attribute_id integer NOT NULL REFERENCES mydb.attributes(id) ON DELETE CASCADE,
    company_id          integer,
    axes                integer[] NOT NULL CHECK (cardinality(axes) BETWEEN 1 AND 4),
    unit                text CHECK (unit IN ('мм', 'см', 'м')),
    -- Первые две оси по убыванию: у плитки ПВХ «127х600» и «600х127» — одна
    -- плитка, и длина — большее число.
    largest_first       boolean NOT NULL DEFAULT false,
    created_at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE NULLS NOT DISTINCT (source_attribute_id, company_id)
);

-- Переключатель: фильтры индекса из слоя, сведение при записи выключено,
-- решения словаря — только словарь. Нет строки — выключено.
CREATE TABLE IF NOT EXISTS mydb.filter_layer_settings (
    id      boolean PRIMARY KEY DEFAULT true CHECK (id),
    enabled boolean NOT NULL DEFAULT false
);
INSERT INTO mydb.filter_layer_settings (id, enabled) VALUES (true, false) ON CONFLICT DO NOTHING;

-- Правила, записанные словарём слоя (ручки /admin/filter-layer), — только для
-- слоя: сведение при записи их не читает ни при каком положении
-- переключателя. Иначе правило, записанное заранее, переписало бы карточки со
-- следующим фидом, и откатить это было бы нечем (у таких правил нет записи
-- для отката).
ALTER TABLE mydb.attribute_name_mappings
    ADD COLUMN IF NOT EXISTS layer_only boolean NOT NULL DEFAULT false;
ALTER TABLE mydb.attribute_value_mappings
    ADD COLUMN IF NOT EXISTS layer_only boolean NOT NULL DEFAULT false;
