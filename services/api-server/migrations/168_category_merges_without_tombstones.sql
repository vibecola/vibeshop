-- 168: Объединение категорий без надгробий.
--
-- С миграции 100 объединённый источник оставался строкой в mydb.categories с
-- merged_into_id — «надгробием», ради обратимости. За один день 2026-09-13 это
-- обошлось так:
--   * полная переиндексация catalog подняла 32 надгробия обратно на витрину;
--   * надгробие нельзя удалить: category_merges держал его внешним ключом, и
--     временная категория проверки осталась в базе навсегда;
--   * 25 запросов по дереву обязаны помнить WHERE merged_into_id IS NULL —
--     один забытый и есть дубль у покупателя.
--
-- Теперь объединение удаляет источник сразу, а для отката хранит снимок в
-- записи объединения: строку категории, привязки комнат и характеристик.
-- Связь «удалённый id → живая категория» живёт в category_merges (source_id и
-- target_id — простые числа, без внешних ключей, как from_category_id в
-- category_merge_items) и читается функцией mydb.live_category_id.
--
-- Колонки merged_into_id / merged_at / merged_by здесь НЕ удаляются: во время
-- выката несколько секунд работает старый код, который их читает. Код с этой
-- миграцией их уже не трогает; удалит их следующая миграция.

-- ──────────────────────────────────────────────────────────────
-- 1. Во что превратился id
-- ──────────────────────────────────────────────────────────────

-- Живой id — он сам. Удалённый объединением — живая цель по цепочке активных
-- объединений (346 → 262 → 53 даёт 53). Ни то ни другое — NULL. Глубина
-- ограничена: цикл в записях не должен вешать запрос.
CREATE OR REPLACE FUNCTION mydb.live_category_id(p_id integer)
RETURNS integer
LANGUAGE sql STABLE
AS $$
    WITH RECURSIVE chain(id, depth) AS (
        SELECT p_id, 0
        UNION ALL
        SELECT m.target_id, chain.depth + 1
        FROM chain
        JOIN mydb.category_merges m
          ON m.source_id = chain.id AND m.status = 'active'
        WHERE chain.depth < 20
          AND NOT EXISTS (SELECT 1 FROM mydb.categories c WHERE c.id = chain.id)
    )
    SELECT chain.id
    FROM chain
    WHERE EXISTS (SELECT 1 FROM mydb.categories c WHERE c.id = chain.id)
    ORDER BY chain.depth
    LIMIT 1
$$;

COMMENT ON FUNCTION mydb.live_category_id(integer) IS
    'Живая категория для id: сам id, если строка есть; иначе цель по цепочке активных объединений; иначе NULL';

-- ──────────────────────────────────────────────────────────────
-- 2. Запись объединения хранит всё, что нужно для отката
-- ──────────────────────────────────────────────────────────────

ALTER TABLE mydb.category_merges
    ADD COLUMN IF NOT EXISTS source_name       TEXT,
    ADD COLUMN IF NOT EXISTS target_name       TEXT,
    ADD COLUMN IF NOT EXISTS source_snapshot   JSONB,
    ADD COLUMN IF NOT EXISTS source_rooms      JSONB,
    ADD COLUMN IF NOT EXISTS source_attributes JSONB;

COMMENT ON COLUMN mydb.category_merges.source_snapshot IS
    'Строка категории-источника на момент объединения (без merged_*), из неё откат воссоздаёт категорию с тем же id';

UPDATE mydb.category_merges m
   SET source_name = c.name
  FROM mydb.categories c
 WHERE c.id = m.source_id AND m.source_name IS NULL;

UPDATE mydb.category_merges m
   SET target_name = c.name
  FROM mydb.categories c
 WHERE c.id = m.target_id AND m.target_name IS NULL;

-- Снимки существующих надгробий — ровно то, что сохранило бы новое объединение.
UPDATE mydb.category_merges m
   SET source_snapshot = to_jsonb(c) - 'merged_into_id' - 'merged_at' - 'merged_by',
       source_rooms = COALESCE((SELECT jsonb_agg(to_jsonb(rc) ORDER BY rc.room_id)
                                FROM mydb.room_categories rc
                                WHERE rc.category_id = c.id), '[]'::jsonb),
       source_attributes = COALESCE((SELECT jsonb_agg(to_jsonb(ca) ORDER BY ca.attribute_id)
                                     FROM mydb.category_attributes ca
                                     WHERE ca.category_id = c.id), '[]'::jsonb)
  FROM mydb.categories c
 WHERE c.id = m.source_id
   AND m.status = 'active'
   AND c.merged_into_id = m.target_id;

-- Отказ с перечислением, а не молчаливая потеря: удалять можно только
-- надгробие, у которого есть снимок и нет живых потомков.
DO $$
DECLARE
    bad text;
BEGIN
    SELECT string_agg(c.id::text, ', ' ORDER BY c.id) INTO bad
      FROM mydb.categories c
     WHERE c.merged_into_id IS NOT NULL
       AND NOT EXISTS (
           SELECT 1 FROM mydb.category_merges m
            WHERE m.source_id = c.id AND m.status = 'active'
              AND m.target_id = c.merged_into_id
              AND m.source_snapshot IS NOT NULL);
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION
            'Миграция 168 остановлена: надгробия без активного объединения со снимком: %', bad;
    END IF;

    SELECT string_agg(c.id::text, ', ' ORDER BY c.id) INTO bad
      FROM mydb.categories c
      JOIN mydb.categories p ON p.id = c.parent_id
     WHERE p.merged_into_id IS NOT NULL AND c.merged_into_id IS NULL;
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION
            'Миграция 168 остановлена: у надгробий есть живые подкатегории: %', bad;
    END IF;
END;
$$;

-- ──────────────────────────────────────────────────────────────
-- 3. История не держит строки категорий
-- ──────────────────────────────────────────────────────────────

ALTER TABLE mydb.category_merges
    DROP CONSTRAINT IF EXISTS category_merges_source_id_fkey,
    DROP CONSTRAINT IF EXISTS category_merges_target_id_fkey;

CREATE INDEX IF NOT EXISTS idx_category_merges_active_source
    ON mydb.category_merges (source_id)
    WHERE status = 'active';

-- ──────────────────────────────────────────────────────────────
-- 4. Надгробия уходят
-- ──────────────────────────────────────────────────────────────

-- Одним оператором: ссылки merged_into_id между надгробиями (цепочки)
-- проверяются в конце оператора, когда удалены уже все. Привязки комнат и
-- характеристики уходят каскадом — они в снимках. Товаров в надгробиях нет:
-- объединение переносит их все, а живые отбил бы триггер.
DELETE FROM mydb.categories WHERE merged_into_id IS NOT NULL;
