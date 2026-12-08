-- 167: Фантомные категории. Два правила, из-за которых экран и сервер говорили
-- разное об одной и той же категории.
--
-- 1. prevent_hard_delete_category считала ЛЮБУЮ строку products, включая мягко
--    удалённые. Счётчик дерева при этом считает deleted_at IS NULL, поэтому на
--    экране была пустая категория, которую сервер отказывался удалять:
--    «Постеры» (id=425) на проде, «Радиаторы алюминиевые боковое подключение»
--    (id=309) в деве. Теперь удаление держат только живые товары.
--
-- 2. unique_category_name был UNIQUE (name): глобально и с учётом регистра.
--    Отсюда две беды сразу.
--
--    Надгробие объединения (merged_into_id IS NOT NULL) не приезжает в браузер
--    вовсе: его нет ни в дереве, ни во вкладке «Предложенные». Имя оно при этом
--    держало навсегда, и освободить его человеку было нечем — найти строку не
--    через что. Теперь имя занимает только видимая строка.
--
--    Регистр давал обход отказа: «Клей» занято — заводим «клей». Так в каталоге
--    появились «клей», «наклейки» и «лепной декор» со строчной буквы. Теперь
--    уникальность считается по lower(name), и обход закрыт.
--
-- Что НЕ меняется. Ожидающее предложение (is_verified = FALSE) имя держит
-- по-прежнему: оно видно во вкладке «Предложенные», и это честный конфликт.
-- Уникальность slug остаётся глобальной, включая надгробия: generate_unique_slug
-- сам подберёт свободный, а адрес каталога переживать объединение обязан.
--
-- Накат остановится, если в таблице уже есть имена, совпадающие без учёта
-- регистра. Это намеренно: молча слить такие строки миграция не вправе, а
-- отказ с перечислением показывает, что именно разбирать руками.

BEGIN;

-- ──────────────────────────────────────────────────────────────
-- 1. Удаление категории держат только живые товары
-- ──────────────────────────────────────────────────────────────

CREATE OR REPLACE FUNCTION mydb.prevent_hard_delete_category()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM mydb.productgroup pg
        JOIN mydb.products p ON p.group_id = pg.id
        WHERE pg.category_id = OLD.id
          AND p.deleted_at IS NULL
    ) THEN
        RAISE EXCEPTION
            'Нельзя удалить категорию "%" (id=%) — в ней есть товары. Сначала переместите или удалите все товары.',
            OLD.name, OLD.id;
    END IF;
    RETURN OLD;
END;
$$;

-- ──────────────────────────────────────────────────────────────
-- 2. Имя занимает только видимая строка
-- ──────────────────────────────────────────────────────────────

-- Сначала отказ с перечислением: без него накат упал бы на CREATE UNIQUE INDEX
-- сообщением «could not create unique index», в котором не видно ни одного имени.
DO $$
DECLARE
    conflicts text;
BEGIN
    SELECT string_agg(detail, E'\n' ORDER BY detail)
      INTO conflicts
      FROM (
          SELECT string_agg(id || ' «' || name || '»', ', ' ORDER BY id) AS detail
            FROM mydb.categories
           WHERE merged_into_id IS NULL
           GROUP BY lower(name)
          HAVING count(*) > 1
      ) AS duplicates;

    IF conflicts IS NOT NULL THEN
        RAISE EXCEPTION
            'Миграция 167 остановлена: имена категорий совпадают без учёта регистра. Разберите дубли (объедините или переименуйте) и повторите накат.%',
            E'\n' || conflicts;
    END IF;
END;
$$;

ALTER TABLE mydb.categories DROP CONSTRAINT IF EXISTS unique_category_name;

CREATE UNIQUE INDEX IF NOT EXISTS uq_categories_name_lower
    ON mydb.categories (lower(name))
    WHERE merged_into_id IS NULL;

COMMENT ON INDEX mydb.uq_categories_name_lower IS
    'Имя категории уникально среди видимых строк и без учёта регистра. '
    'Надгробия объединения (merged_into_id IS NOT NULL) имя не держат: '
    'их нет ни в дереве, ни в предложке, и освободить имя было бы нечем.';

COMMIT;
