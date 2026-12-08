-- 170: Кто поставил категорию группе товаров: импорт или человек.
--
-- Импорт затирал ручную раскладку. upsert_import_group писал
-- COALESCE(цель папки, текущая), assign_import_category ставил цель всем
-- группам папки. Папку «декор» сопоставили с разделом «Декор», вазы разложили
-- по «Вазам», пришёл изменённый фид — вазы снова в «Декоре».
--
-- Теперь у группы есть пометка. 'import' — категория следует за папкой,
-- 'manual' — её выбрал человек, и папка её не трогает (кроме пустой категории:
-- товар без категории не должен застрять навсегда).
--
-- Разовая пометка 'manual' ничего не двигает. Она закрепляет ровно то, что
-- импорт и сейчас не трогает или трогать не должен:
--   1. группы без import_group_key — заведены руками;
--   2. импортные группы, чья категория не совпадает с живой целью папки, —
--      их переложили (проходка «Освещения», ручные правки);
--   3. импортные группы с категорией в несопоставленной папке — сейчас их
--      бережёт COALESCE, после этой миграции будет беречь пометка.
--      Сюда же попадают группы без source_category_norm (записаны до миграции
--      166 и с тех пор не переимпортированы: на 2026-09-14 это 11 351 группа,
--      живые у Лайттеха, ПОЛЫ.com, Аладдина, МТМ керамики, Баженовых). Их
--      категорию ставил человек (проходка «Освещения») или старый импорт до
--      очереди; без пометки первое же сопоставление папки после возобновления
--      фида вернуло бы разложенное обратно. Вернуть такой товар к папке —
--      «Брать из выгрузки» в карточке.

ALTER TABLE mydb.productgroup
    ADD COLUMN IF NOT EXISTS category_source TEXT NOT NULL DEFAULT 'import'
    CHECK (category_source IN ('import', 'manual'));

COMMENT ON COLUMN mydb.productgroup.category_source IS
    'Кто поставил категорию: import — следует за папкой выгрузки, manual — выбрал человек, импорт её не меняет';

UPDATE mydb.productgroup
   SET category_source = 'manual'
 WHERE import_group_key IS NULL;

-- Таблицу сопоставлений заводит catalog-importer. На пустой базе разработчика
-- её может не быть — тогда ветки 2 и 3 пропускаются, помечать там нечего.
DO $$
BEGIN
    IF to_regclass('catalog_import.category_mappings') IS NULL THEN
        RAISE NOTICE 'Миграция 170: catalog_import.category_mappings нет, пометка по сопоставлениям пропущена';
        RETURN;
    END IF;

    WITH targets AS (
        SELECT m.company_id,
               m.source_path_norm,
               mydb.live_category_id(m.target_category_id) AS live_id
          FROM catalog_import.category_mappings m
         WHERE m.target_category_id IS NOT NULL
    )
    UPDATE mydb.productgroup pg
       SET category_source = 'manual'
      FROM targets t
     WHERE t.company_id = pg.company_id
       AND t.source_path_norm = pg.source_category_norm
       AND t.live_id IS NOT NULL
       AND pg.import_group_key IS NOT NULL
       AND pg.category_id IS NOT NULL
       AND pg.category_id <> t.live_id;

    UPDATE mydb.productgroup pg
       SET category_source = 'manual'
     WHERE pg.import_group_key IS NOT NULL
       AND pg.category_id IS NOT NULL
       AND NOT EXISTS (
           SELECT 1
             FROM catalog_import.category_mappings m
            WHERE m.company_id = pg.company_id
              AND m.source_path_norm = pg.source_category_norm
              AND m.target_category_id IS NOT NULL
       );
END;
$$;
