-- Имя характеристики уникально без учёта регистра, лишних пробелов и ё/е (NEC-590).
--
-- Та же болезнь, что у значений (миграция 182), уровнем выше: «Материал» и
-- «МАТЕРИАЛ», «Мощность, вт» и «Мощность, Вт» были разными характеристиками.
-- На проде 2026-10-09: 39 групп, 39 лишних строк справочника. Импорт приводит
-- имя к «С заглавной» (`models/products._normalize_attrs`), кабинет искал точным
-- сравнением, и каждое новое написание заводило двойника: у товаров одного
-- поставщика мощность лежала под одним именем, у другого — под соседним.
--
-- Правило «одно ли это имя» — та же функция mydb.attr_value_key, что у значений,
-- и по ней же уникальный индекс: пути записи ищут имя через неё.

-- Кто остаётся. Характеристика, стоящая в наборе хоть одной категории, — её
-- выбирал человек (NEC-538), у неё выставлены тип и единица: «Форма» (enum,
-- 4 товара, две категории) остаётся, а не «ФОРМА» (text, 133 товара). Дальше —
-- у кого больше товаров, при равенстве — старшая.
CREATE TEMP TABLE _attr_merge ON COMMIT DROP AS
WITH usage AS (
    SELECT a.id, a.name, mydb.attr_value_key(a.name) AS key,
           EXISTS (SELECT 1 FROM mydb.category_attributes ca
                    WHERE ca.attribute_id = a.id) AS important,
           coalesce(u.n, 0) AS n
      FROM mydb.attributes a
      LEFT JOIN (SELECT av.attribute_id, count(*) AS n
                   FROM mydb.attribute_values av
                   JOIN mydb.product_attributes pa ON pa.attribute_value_id = av.id
                  GROUP BY av.attribute_id) u ON u.attribute_id = a.id
), ranked AS (
    SELECT id,
           first_value(id) OVER w        AS keeper_id,
           first_value(important) OVER w AS keeper_important,
           count(*) OVER (PARTITION BY key) AS group_size,
           -- Написание для оставшейся: не набранное капсом (заглавных больше,
           -- чем строчных), а из таких — где заглавных больше. «Мощность, Вт»
           -- лучше «Мощность, вт» (это след capitalize() импорта), «Бренд»
           -- лучше «БРЕНД».
           first_value(name) OVER (
               PARTITION BY key
               ORDER BY (letters.upper <= letters.lower) DESC, letters.upper DESC, id
           ) AS best_name
      FROM usage
     CROSS JOIN LATERAL (
           SELECT count(*) FILTER (WHERE c <> lower(c)) AS upper,
                  count(*) FILTER (WHERE c <> upper(c)) AS lower
             FROM regexp_split_to_table(name, '') AS c) letters
    WINDOW w AS (PARTITION BY key ORDER BY important DESC, n DESC, id)
)
SELECT id AS loser_id, keeper_id, keeper_important, best_name
  FROM ranked
 WHERE group_size > 1 AND id <> keeper_id;

-- Значения сливаемых характеристик съезжаются в одну, и те, что совпали по
-- ключу, склеиваются — как в миграции 182. Остаётся значение оставшейся
-- характеристики, иначе канон, иначе то, где больше товаров.
CREATE TEMP TABLE _attr_val_merge ON COMMIT DROP AS
WITH involved AS (
    SELECT av.id, av.attribute_id, av.is_canonical,
           coalesce(m.keeper_id, av.attribute_id) AS target_attribute,
           mydb.attr_value_key(av.display_value) AS key,
           (SELECT count(*) FROM mydb.product_attributes pa
             WHERE pa.attribute_value_id = av.id) AS n
      FROM mydb.attribute_values av
      LEFT JOIN _attr_merge m ON m.loser_id = av.attribute_id
     WHERE av.attribute_id IN (SELECT loser_id FROM _attr_merge
                               UNION SELECT keeper_id FROM _attr_merge)
), ranked AS (
    SELECT id,
           first_value(id) OVER (
               PARTITION BY target_attribute, key
               ORDER BY (attribute_id = target_attribute) DESC, is_canonical DESC, n DESC, id
           ) AS keeper_id,
           count(*) OVER (PARTITION BY target_attribute, key) AS group_size
      FROM involved
)
SELECT id AS loser_id, keeper_id
  FROM ranked
 WHERE group_size > 1 AND id <> keeper_id;

-- Что склеено, записывается до склейки: строка удаляемой характеристики
-- целиком, её значения, категории и группы товаров, где она стояла. Значения,
-- склеенные по ключу, — в mydb.attribute_value_merges, как у миграции 182.
CREATE TABLE IF NOT EXISTS mydb.attribute_merges (
    loser_id         integer     PRIMARY KEY,
    keeper_id        integer     NOT NULL,
    loser_name       text        NOT NULL,
    keeper_name      text        NOT NULL,
    loser            jsonb       NOT NULL,
    value_ids        integer[]   NOT NULL DEFAULT '{}',
    category_ids     integer[]   NOT NULL DEFAULT '{}',
    productgroup_ids integer[]   NOT NULL DEFAULT '{}',
    merged_at        timestamptz NOT NULL DEFAULT now()
);

COMMENT ON TABLE mydb.attribute_merges IS
    'Характеристики, склеенные миграцией 197 (регистр, пробелы, ё/е в имени): что ушло, куда и где стояло';

INSERT INTO mydb.attribute_merges
       (loser_id, keeper_id, loser_name, keeper_name, loser, value_ids, category_ids, productgroup_ids)
SELECT m.loser_id, m.keeper_id, l.name, k.name, to_jsonb(l),
       coalesce((SELECT array_agg(av.id ORDER BY av.id)
                   FROM mydb.attribute_values av WHERE av.attribute_id = m.loser_id), '{}'),
       coalesce((SELECT array_agg(ca.category_id ORDER BY ca.category_id)
                   FROM mydb.category_attributes ca WHERE ca.attribute_id = m.loser_id), '{}'),
       coalesce((SELECT array_agg(v.productgroup_id ORDER BY v.productgroup_id)
                   FROM mydb.productgroup_variation_attributes v
                  WHERE v.attribute_id = m.loser_id), '{}')
  FROM _attr_merge m
  JOIN mydb.attributes l ON l.id = m.loser_id
  JOIN mydb.attributes k ON k.id = m.keeper_id
ON CONFLICT (loser_id) DO NOTHING;

INSERT INTO mydb.attribute_value_merges
       (loser_id, keeper_id, attribute_id, loser_display, keeper_display, product_ids)
SELECT m.loser_id, m.keeper_id, l.attribute_id, l.display_value, k.display_value,
       coalesce((SELECT array_agg(pa.product_id ORDER BY pa.product_id)
                   FROM mydb.product_attributes pa
                  WHERE pa.attribute_value_id = m.loser_id), '{}')
  FROM _attr_val_merge m
  JOIN mydb.attribute_values l ON l.id = m.loser_id
  JOIN mydb.attribute_values k ON k.id = m.keeper_id
ON CONFLICT (loser_id) DO NOTHING;

COMMENT ON TABLE mydb.attribute_value_merges IS
    'Значения характеристик, склеенные по ключу миграциями 182 (внутри характеристики) и 197 (при склейке имён): что ушло, куда и у каких товаров стояло';

-- ── значения ────────────────────────────────────────────────────────────────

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
          FROM _attr_val_merge m
          JOIN mydb.attribute_values l ON l.id = m.loser_id
         GROUP BY m.keeper_id) agg
 WHERE k.id = agg.keeper_id;

-- У товара уже есть оставшееся значение: связь с вариантом лишняя.
DELETE FROM mydb.product_attributes pa
 USING _attr_val_merge m
 WHERE pa.attribute_value_id = m.loser_id
   AND EXISTS (SELECT 1 FROM mydb.product_attributes k
                WHERE k.product_id = pa.product_id
                  AND k.attribute_value_id = m.keeper_id);

-- У товара два удаляемых варианта одной группы: остаётся связь с меньшим id.
DELETE FROM mydb.product_attributes pa
 USING _attr_val_merge m
 WHERE pa.attribute_value_id = m.loser_id
   AND EXISTS (SELECT 1 FROM mydb.product_attributes o
                 JOIN _attr_val_merge m2 ON m2.loser_id = o.attribute_value_id
                WHERE o.product_id = pa.product_id
                  AND m2.keeper_id = m.keeper_id
                  AND o.attribute_value_id < pa.attribute_value_id);

UPDATE mydb.product_attributes pa
   SET attribute_value_id = m.keeper_id
  FROM _attr_val_merge m
 WHERE pa.attribute_value_id = m.loser_id;

-- Решения по значениям (NEC-591), сводившие к удаляемому значению, теперь
-- сводят к оставшемуся.
UPDATE mydb.attribute_value_mappings vm
   SET canonical_value_ids = (
           SELECT array_agg(coalesce(m.keeper_id, x.id) ORDER BY x.o)
             FROM unnest(vm.canonical_value_ids) WITH ORDINALITY AS x(id, o)
             LEFT JOIN _attr_val_merge m ON m.loser_id = x.id)
 WHERE vm.canonical_value_ids && (SELECT array_agg(loser_id) FROM _attr_val_merge);

DELETE FROM mydb.attribute_values av
 USING _attr_val_merge m
 WHERE av.id = m.loser_id;

-- Оставшиеся значения переезжают как есть: id не меняется, связи товаров целы.
UPDATE mydb.attribute_values av
   SET attribute_id = m.keeper_id
  FROM _attr_merge m
 WHERE av.attribute_id = m.loser_id;

-- ── всё, что ссылается на характеристику ────────────────────────────────────

-- Решения по значениям: переезжают, если у оставшейся про это написание решения
-- ещё нет; остальные уйдут вместе с характеристикой (ON DELETE CASCADE).
WITH pick AS (
    SELECT DISTINCT ON (m.keeper_id, vm.raw_key) vm.id, m.keeper_id
      FROM mydb.attribute_value_mappings vm
      JOIN _attr_merge m ON m.loser_id = vm.attribute_id
     WHERE NOT EXISTS (SELECT 1 FROM mydb.attribute_value_mappings k
                        WHERE k.attribute_id = m.keeper_id AND k.raw_key = vm.raw_key)
     ORDER BY m.keeper_id, vm.raw_key, vm.id
)
UPDATE mydb.attribute_value_mappings vm
   SET attribute_id = pick.keeper_id
  FROM pick
 WHERE vm.id = pick.id;

-- Наборы категорий: строка оставшейся главнее (её порядок и обязательность).
WITH pick AS (
    SELECT DISTINCT ON (ca.category_id, m.keeper_id) ca.category_id, ca.attribute_id, m.keeper_id
      FROM mydb.category_attributes ca
      JOIN _attr_merge m ON m.loser_id = ca.attribute_id
     WHERE NOT EXISTS (SELECT 1 FROM mydb.category_attributes k
                        WHERE k.category_id = ca.category_id AND k.attribute_id = m.keeper_id)
     ORDER BY ca.category_id, m.keeper_id, ca.attribute_id
)
UPDATE mydb.category_attributes ca
   SET attribute_id = pick.keeper_id
  FROM pick
 WHERE ca.category_id = pick.category_id AND ca.attribute_id = pick.attribute_id;

-- Оси вариаций групп товаров.
WITH pick AS (
    SELECT DISTINCT ON (v.productgroup_id, m.keeper_id) v.productgroup_id, v.attribute_id, m.keeper_id
      FROM mydb.productgroup_variation_attributes v
      JOIN _attr_merge m ON m.loser_id = v.attribute_id
     WHERE NOT EXISTS (SELECT 1 FROM mydb.productgroup_variation_attributes k
                        WHERE k.productgroup_id = v.productgroup_id AND k.attribute_id = m.keeper_id)
     ORDER BY v.productgroup_id, m.keeper_id, v.attribute_id
)
UPDATE mydb.productgroup_variation_attributes v
   SET attribute_id = pick.keeper_id
  FROM pick
 WHERE v.productgroup_id = pick.productgroup_id AND v.attribute_id = pick.attribute_id;

-- ── сама характеристика ─────────────────────────────────────────────────────

-- Удаляемые уходят первыми: оставшаяся может взять написание одной из них.
DELETE FROM mydb.attributes a
 USING _attr_merge m
 WHERE a.id = m.loser_id;

-- Единица и участие в фильтрах, выставленные у удалённой, не теряются. Тип
-- остаётся свой: у двойников он чаще ошибочный («Цветовая температура, К» с
-- типом «цвет»). Имя набранной в категории характеристики не трогается — его
-- выбирал человек; у остальных берётся лучшее написание группы.
UPDATE mydb.attributes k
   SET unit = CASE WHEN k.value_type = 'number' THEN coalesce(k.unit, agg.unit) ELSE k.unit END,
       is_filterable = coalesce(k.is_filterable, false) OR agg.is_filterable,
       name = CASE WHEN agg.keeper_important THEN k.name ELSE agg.best_name END
  FROM (SELECT am.keeper_id,
               bool_or(am.keeper_important) AS keeper_important,
               max(am.best_name) AS best_name,
               max(l.loser->>'unit') AS unit,
               bool_or(coalesce((l.loser->>'is_filterable')::boolean, false)) AS is_filterable
          FROM _attr_merge am
          JOIN mydb.attribute_merges l ON l.loser_id = am.loser_id
         GROUP BY am.keeper_id) agg
 WHERE k.id = agg.keeper_id;

-- После склейки ключи различны, значит и вычищенные написания различны.
UPDATE mydb.attributes
   SET name = mydb.attr_value_clean(name)
 WHERE name <> mydb.attr_value_clean(name);

CREATE UNIQUE INDEX IF NOT EXISTS uq_attributes_name_key
    ON mydb.attributes (mydb.attr_value_key(name));
