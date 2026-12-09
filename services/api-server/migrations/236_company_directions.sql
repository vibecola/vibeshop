-- Направления компании в комплектации: «чем вы занимаетесь» своими словами.
--
-- Заявку компании видели только по каталогу: продаёт ли она в категории заявки.
-- Мастер латунных светильников на заказ и салон штор без выгруженного каталога
-- не видели ничего. Теперь компания описывает себя текстом, нейросеть делит
-- описание на направления и сопоставляет их с категориями каталога, а заявка
-- в этих категориях видна компании так же, как по товарам.
--
-- Новые таблицы, старое не трогается: работающий api-server их просто не читает.

-- Описание целиком и области работы. Одна строка на компанию.
CREATE TABLE IF NOT EXISTS mydb.company_procurement_profiles (
    company_id    int PRIMARY KEY REFERENCES mydb.companies(id) ON DELETE CASCADE,
    about_text    text NOT NULL CHECK (char_length(about_text) BETWEEN 1 AND 3000),
    service_area  text CHECK (char_length(service_area) <= 200),
    delivery_area text CHECK (char_length(delivery_area) <= 200),
    updated_at    timestamptz NOT NULL DEFAULT now()
);

-- Направления. Набор пишется целиком при сохранении (как контакты), поэтому
-- id направления наружу ни к чему не привязан.
CREATE TABLE IF NOT EXISTS mydb.company_directions (
    id         bigserial PRIMARY KEY,
    company_id int NOT NULL REFERENCES mydb.companies(id) ON DELETE CASCADE,
    title      text NOT NULL CHECK (char_length(title) BETWEEN 1 AND 80),
    -- product — продаёт готовое, custom — делает на заказ, service — услуга (монтаж, замер).
    kind       text NOT NULL CHECK (kind IN ('product', 'custom', 'service')),
    -- Слова компании, из которых направление выведено: показываются под карточкой.
    quote      text CHECK (char_length(quote) <= 300),
    sort_order int NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_company_directions_company
    ON mydb.company_directions (company_id, sort_order);

-- Теги направления: слова компании и категория каталога, которую они означают.
-- По ним и подбираются заявки, поэтому «+ добавить» у направления — это выбор
-- категории, а не подпись. Без внешнего ключа на categories, как у промокода:
-- объединение категорий удаляет источник, а выбор компании должен это пережить —
-- id резолвится через mydb.live_category_id в момент чтения.
CREATE TABLE IF NOT EXISTS mydb.company_direction_tags (
    direction_id bigint NOT NULL REFERENCES mydb.company_directions(id) ON DELETE CASCADE,
    category_id  int NOT NULL CHECK (category_id > 0),
    label        text NOT NULL CHECK (char_length(label) BETWEEN 1 AND 60),
    sort_order   int NOT NULL DEFAULT 0,
    PRIMARY KEY (direction_id, category_id)
);

CREATE INDEX IF NOT EXISTS ix_company_direction_tags_category
    ON mydb.company_direction_tags (category_id);
