-- NEC-671. Категорию и характеристику включаем после выкладки,
-- затем переиндексируем только эту категорию.
CREATE TABLE IF NOT EXISTS mydb.category_filter_layer_overrides (
    category_id  integer NOT NULL REFERENCES mydb.categories(id) ON DELETE CASCADE,
    attribute_id integer NOT NULL REFERENCES mydb.attributes(id) ON DELETE CASCADE,
    PRIMARY KEY (category_id, attribute_id)
);
