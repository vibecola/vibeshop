-- 169: Колонки надгробий объединения уходят из схемы.
--
-- Миграция 168 удалила строки-надгробия и перевела откат объединения на снимки
-- в category_merges, но колонки merged_into_id / merged_at / merged_by
-- оставила: во время того выката несколько секунд работал предыдущий образ,
-- который их читал. Образ 168 их уже не читает — только вычитает имена ключей
-- из to_jsonb(c), а это без колонок так же безопасно.
--
-- Вместе с merged_into_id уходят:
--   * индекс idx_categories_merged_into и внешний ключ на categories(id)
--     (ключ снимается вместе с колонкой);
--   * условие WHERE merged_into_id IS NULL у uq_categories_name_lower.
--     Надгробий, которые имя не держали, больше нет: имя уникально по всей
--     таблице без учёта регистра. Ожидающее предложение (is_verified = FALSE)
--     держит имя, как и прежде.
--
-- Накат остановится, если строки с заполненными merged_* или дубли имён без
-- учёта регистра всё-таки есть: молча потерять надгробие миграция не вправе, а
-- падение на CREATE UNIQUE INDEX не показало бы ни одного имени.

-- ──────────────────────────────────────────────────────────────
-- 1. Отказ с перечислением
-- ──────────────────────────────────────────────────────────────

DO $$
DECLARE
    bad text;
BEGIN
    SELECT string_agg(id::text, ', ' ORDER BY id) INTO bad
      FROM mydb.categories
     WHERE merged_into_id IS NOT NULL
        OR merged_at IS NOT NULL
        OR merged_by IS NOT NULL;
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION
            'Миграция 169 остановлена: у категорий заполнены merged_*: %. Это надгробия, которые миграция 168 должна была удалить.', bad;
    END IF;

    SELECT string_agg(detail, E'\n' ORDER BY detail) INTO bad
      FROM (
          SELECT string_agg(id || ' «' || name || '»', ', ' ORDER BY id) AS detail
            FROM mydb.categories
           GROUP BY lower(name)
          HAVING count(*) > 1
      ) AS duplicates;
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION
            'Миграция 169 остановлена: имена категорий совпадают без учёта регистра. Разберите дубли и повторите накат.%',
            E'\n' || bad;
    END IF;
END;
$$;

-- ──────────────────────────────────────────────────────────────
-- 2. Имя уникально по всей таблице
-- ──────────────────────────────────────────────────────────────

-- Сначала индекс, потом колонки: DROP COLUMN снёс бы частичный индекс молча,
-- и между операторами имя не было бы защищено ничем. В одной транзакции окна
-- нет — таблица заблокирована до COMMIT.
DROP INDEX IF EXISTS mydb.uq_categories_name_lower;

CREATE UNIQUE INDEX uq_categories_name_lower
    ON mydb.categories (lower(name));

COMMENT ON INDEX mydb.uq_categories_name_lower IS
    'Имя категории уникально без учёта регистра по всей таблице: «Клей» и «клей» — одно имя. '
    'Надгробий объединения с миграции 168 нет, откат объединения хранит снимок в category_merges.';

-- ──────────────────────────────────────────────────────────────
-- 3. Колонки надгробий
-- ──────────────────────────────────────────────────────────────

DROP INDEX IF EXISTS mydb.idx_categories_merged_into;

ALTER TABLE mydb.categories
    DROP COLUMN IF EXISTS merged_into_id,
    DROP COLUMN IF EXISTS merged_at,
    DROP COLUMN IF EXISTS merged_by;
