-- Словарь работ и прайс мастера (NEC-356,
-- docs/plans/2026-09-24-master-works-design.md).
--
-- mydb.master_works — одна таблица и для канона, и для сырых строк мастеров.
-- Мастер печатает «установка смесителя»: попал в словарь или его алиас —
-- строка каноническая; не попал — сохраняется как написана (is_canonical =
-- false) и ждёт решения админа. Сырое остаётся видно сразу, решение
-- принимается один раз — тот же принцип, что у значений характеристик.
--
-- Уникальность — по тому же ключу, что у значений характеристик
-- (mydb.attr_value_key, миграция 182): регистр, лишние пробелы и ё/е не
-- различаются. Он же делает сырые строки общими: второй сантехник, написавший
-- «установка смесителя», попадает в ту же запись, а не создаёт свою.
--
-- Цены — рубли целым числом, не копейки: это ориентир «от 500», а не сумма к
-- оплате.
--
-- Права api_server приходят из ALTER DEFAULT PRIVILEGES миграции 157.

CREATE TABLE IF NOT EXISTS mydb.master_works (
    id serial PRIMARY KEY,
    specialization_id integer NOT NULL
        REFERENCES mydb.specializations(id) ON DELETE CASCADE,
    name varchar(200) NOT NULL,
    unit text NOT NULL
        CHECK (unit IN ('point', 'piece', 'meter', 'sqm', 'hour', 'visit', 'object')),
    aliases text[] NOT NULL DEFAULT '{}',
    is_canonical boolean NOT NULL DEFAULT false,
    suggested_by_specialist_id integer
        REFERENCES mydb.specialists(id) ON DELETE SET NULL,
    -- Подсказка мастеру в пустом поле цены («обычно 400–800»). Клиенту не
    -- показывается. Пусто, пока админ не заполнил: выдуманная «типичная цена»
    -- хуже её отсутствия.
    typical_price_from integer CHECK (typical_price_from >= 0),
    typical_price_to integer CHECK (typical_price_to >= 0),
    sort_order integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_master_works_key
    ON mydb.master_works (specialization_id, mydb.attr_value_key(name));

CREATE TABLE IF NOT EXISTS mydb.specialist_works (
    id serial PRIMARY KEY,
    specialist_id integer NOT NULL
        REFERENCES mydb.specialists(id) ON DELETE CASCADE,
    work_id integer NOT NULL
        REFERENCES mydb.master_works(id) ON DELETE CASCADE,
    price_from integer CHECK (price_from >= 0),
    price_to integer,
    position integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (specialist_id, work_id),
    -- «до» без «от» — не диапазон, а потолок, который клиенту нечем прочитать.
    CHECK (price_to IS NULL OR (price_from IS NOT NULL AND price_to >= price_from))
);

CREATE INDEX IF NOT EXISTS idx_specialist_works_work
    ON mydb.specialist_works (work_id);

ALTER TABLE mydb.specialists
    ADD COLUMN IF NOT EXISTS min_order_rub integer CHECK (min_order_rub >= 0),
    ADD COLUMN IF NOT EXISTS pricing_note varchar(300);
