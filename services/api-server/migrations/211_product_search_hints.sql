-- NEC-627. Значения характеристик, которые вывели мы, а не производитель:
-- размер из названия («Карниз (100х70)мм»), из описания, из составной строки
-- («Размер, мм: 1219x184х2»), цвет из «Цвет арматуры» для общего фильтра «Цвет».
--
-- Правило: в характеристиках товара — только то, что указал производитель, а
-- наша ошибка разбора может задеть максимум поиск. Поэтому это отдельная
-- таблица, и читает её только индексатор Typesense: значения уходят в поля
-- фильтров f_*/fn_* и только там, где у товара нет этой характеристики от
-- производителя. Карточка, кабинет, импорт, выгрузка, лента её не видят
-- (tests/test_search_hints.py сторожит).
--
-- origin — какой проход записал значение («name», «description»,
-- «compound:1086»…): неудачный проход снимается одним DELETE по origin и
-- переиндексацией. В ключе он затем, чтобы снятие одного прохода не уносило
-- то же значение, найденное другим.
--
-- Число для fn_* не хранится: индексатор берёт mydb.attr_numeric(value_text)
-- у числовых характеристик, как у значений производителя. Пишущий присылает
-- значение уже в единице нашей характеристики (размеры — мм).
--
-- Таблица в mydb — права api_server покрыты default privileges (миграция 157).

CREATE TABLE mydb.product_search_hints (
    product_id   integer NOT NULL REFERENCES mydb.products(id) ON DELETE CASCADE,
    attribute_id integer NOT NULL REFERENCES mydb.attributes(id) ON DELETE CASCADE,
    value_text   text    NOT NULL CHECK (length(btrim(value_text)) BETWEEN 1 AND 200),
    origin       text    NOT NULL CHECK (origin ~ '^[a-z0-9_:.-]{1,64}$'),
    created_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (product_id, attribute_id, value_text, origin)
);

CREATE INDEX ix_product_search_hints_origin ON mydb.product_search_hints (origin);
CREATE INDEX ix_product_search_hints_attribute ON mydb.product_search_hints (attribute_id);
