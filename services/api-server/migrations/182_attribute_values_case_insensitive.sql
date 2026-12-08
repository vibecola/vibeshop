-- Значение характеристики уникально без учёта регистра и лишних пробелов (NEC-586).
--
-- «дерево» и «Дерево», «Basic System» и «Basic system» были разными строками
-- справочника, то есть двумя галочками в фильтре на одно и то же. На проде
-- 2026-09-21: 983 такие группы в 43 характеристиках, 5815 товаров. Больше всего
-- у «Стиля» — 242. Уникальный ключ (attribute_id, display_value) регистр
-- различает, а кабинет искал значение точным сравнением и на каждое новое
-- написание заводил новую строку.
--
-- Правило «одно ли это значение» записано одной функцией, и по ней же построен
-- индекс: кабинет, импорт и админка ищут через неё, а не каждый своим lower().
-- Python-овый lower() и lower() базы расходятся на краях, и два правила
-- одного и того же рано или поздно разъехались бы.

-- Написание, в котором значение хранится: без пробелов по краям и без
-- повторных пробелов внутри. Регистр остаётся таким, каким его прислали.
CREATE OR REPLACE FUNCTION mydb.attr_value_clean(v text) RETURNS text
    LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE
    AS $$ SELECT btrim(regexp_replace(v, '\s+', ' ', 'g')) $$;

-- Ключ сравнения: то же написание в нижнем регистре и с «ё» как «е». Поставщики
-- пишут букву как придётся: «Черный» и «Чёрный», «Зеленый» и «Зелёный» лежали
-- разными значениями, и без этого склейка регистра их бы не поймала. Написание
-- при этом не трогается — «ё» остаётся там, где её прислали.
CREATE OR REPLACE FUNCTION mydb.attr_value_key(v text) RETURNS text
    LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE
    AS $$ SELECT replace(lower(mydb.attr_value_clean(v)), 'ё', 'е') $$;

-- В каждой группе остаётся значение, на котором больше всего товаров, при
-- равенстве — самое старое. Так меняется ссылка у меньшего числа товаров, а
-- написание остаётся тем, которым пользуется большинство.
CREATE TEMP TABLE _attr_value_merge ON COMMIT DROP AS
WITH usage AS (
    SELECT av.id, av.attribute_id, mydb.attr_value_key(av.display_value) AS key,
           coalesce(u.n, 0) AS n
      FROM mydb.attribute_values av
      LEFT JOIN (SELECT attribute_value_id, count(*) AS n
                   FROM mydb.product_attributes
                  GROUP BY attribute_value_id) u ON u.attribute_value_id = av.id
), ranked AS (
    SELECT id,
           first_value(id) OVER (PARTITION BY attribute_id, key ORDER BY n DESC, id) AS keeper_id,
           count(*)        OVER (PARTITION BY attribute_id, key)                     AS group_size
      FROM usage
)
SELECT id AS loser_id, keeper_id
  FROM ranked
 WHERE group_size > 1 AND id <> keeper_id;

-- Что склеено, записывается до склейки: снимок, снятый вручную накануне, к
-- выкладке устарел бы — импорты идут постоянно. Строка на каждое удалённое
-- значение: куда оно ушло, как было написано и у каких товаров стояло. Этого
-- хватает, чтобы вернуть любую группу как было.
CREATE TABLE IF NOT EXISTS mydb.attribute_value_merges (
    loser_id       integer     PRIMARY KEY,
    keeper_id      integer     NOT NULL,
    attribute_id   integer     NOT NULL,
    loser_display  text        NOT NULL,
    keeper_display text        NOT NULL,
    product_ids    integer[]   NOT NULL DEFAULT '{}',
    merged_at      timestamptz NOT NULL DEFAULT now()
);

COMMENT ON TABLE mydb.attribute_value_merges IS
    'Значения характеристик, склеенные миграцией 182 (регистр и пробелы): что ушло, куда и у каких товаров стояло';

INSERT INTO mydb.attribute_value_merges
       (loser_id, keeper_id, attribute_id, loser_display, keeper_display, product_ids)
SELECT m.loser_id, m.keeper_id, l.attribute_id, l.display_value, k.display_value,
       coalesce((SELECT array_agg(pa.product_id ORDER BY pa.product_id)
                   FROM mydb.product_attributes pa
                  WHERE pa.attribute_value_id = m.loser_id), '{}')
  FROM _attr_value_merge m
  JOIN mydb.attribute_values l ON l.id = m.loser_id
  JOIN mydb.attribute_values k ON k.id = m.keeper_id;

-- Всё, что человек успел поставить на удаляемый вариант, переезжает на
-- оставшийся: отметку канона, образец цвета, число. Сегодня это пусто у всех,
-- но склейка не должна молча терять то, что появится завтра.
UPDATE mydb.attribute_values k
   SET is_canonical  = k.is_canonical OR agg.is_canonical,
       color_hex     = coalesce(k.color_hex, agg.color_hex),
       base_color_id = coalesce(k.base_color_id, agg.base_color_id),
       numeric_value = coalesce(k.numeric_value, agg.numeric_value)
  FROM (SELECT m.keeper_id,
               bool_or(l.is_canonical) AS is_canonical,
               max(l.color_hex)        AS color_hex,
               max(l.base_color_id)    AS base_color_id,
               max(l.numeric_value)    AS numeric_value
          FROM _attr_value_merge m
          JOIN mydb.attribute_values l ON l.id = m.loser_id
         GROUP BY m.keeper_id) agg
 WHERE k.id = agg.keeper_id;

-- Товары переводятся на оставшееся значение. Связь обновляется на месте, чтобы
-- её id не менялся (по нему кабинет переставляет характеристики), а там, где
-- товару досталось бы две связи на одно значение, лишняя удаляется.

-- У товара уже есть оставшееся значение: связь с вариантом лишняя.
DELETE FROM mydb.product_attributes pa
 USING _attr_value_merge m
 WHERE pa.attribute_value_id = m.loser_id
   AND EXISTS (SELECT 1 FROM mydb.product_attributes k
                WHERE k.product_id = pa.product_id
                  AND k.attribute_value_id = m.keeper_id);

-- У товара два удаляемых варианта одной группы: остаётся связь с меньшим id.
DELETE FROM mydb.product_attributes pa
 USING _attr_value_merge m
 WHERE pa.attribute_value_id = m.loser_id
   AND EXISTS (SELECT 1 FROM mydb.product_attributes o
                 JOIN _attr_value_merge m2 ON m2.loser_id = o.attribute_value_id
                WHERE o.product_id = pa.product_id
                  AND m2.keeper_id = m.keeper_id
                  AND o.attribute_value_id < pa.attribute_value_id);

UPDATE mydb.product_attributes pa
   SET attribute_value_id = m.keeper_id
  FROM _attr_value_merge m
 WHERE pa.attribute_value_id = m.loser_id;

DELETE FROM mydb.attribute_values av
 USING _attr_value_merge m
 WHERE av.id = m.loser_id;

-- После склейки ключи различны, значит и нормализованные написания различны:
-- старый ключ (attribute_id, display_value) это обновление не нарушит.
UPDATE mydb.attribute_values
   SET display_value = mydb.attr_value_clean(display_value)
 WHERE display_value <> mydb.attr_value_clean(display_value);

CREATE UNIQUE INDEX IF NOT EXISTS uq_attribute_values_attribute_key
    ON mydb.attribute_values (attribute_id, mydb.attr_value_key(display_value));
