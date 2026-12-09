-- ============================================================
-- Migration: какой источник видел какой путь категории.
--
-- Зачем: `category_mappings` — одна очередь на компанию, без памяти о том,
-- откуда пришёл путь. Удалённый источник оставлял свои несопоставленные папки
-- в очереди на 30 дней (`delete_stale_unmapped`), и они были неотличимы от
-- живых: у компании с одной живой лентой на четыре товара пульт звал
-- сопоставить 295 папок, 294 из которых остались от двух удалённых лент.
--
-- Строка = «этот путь был в выгрузке этого источника». `feed_source_id IS NULL`
-- — загрузка файлом: у неё нет источника, но её пути так же должны защищать
-- папку от удаления вместе с чужой лентой. Отсюда NULLS NOT DISTINCT: иначе
-- каждая загрузка файлом добавляла бы дубль, а не находила свою строку.
--
-- ON DELETE CASCADE: связи уходят вместе с источником. Решение, какие папки
-- удалить, принимается ДО этого, в той же транзакции (`feed_sources.delete`).
-- ============================================================

CREATE TABLE IF NOT EXISTS catalog_import.category_path_sources (
    company_id        BIGINT NOT NULL,
    source_path_norm  TEXT   NOT NULL,
    feed_source_id    UUID
        REFERENCES catalog_import.feed_sources (id) ON DELETE CASCADE,
    CONSTRAINT category_path_sources_key
        UNIQUE NULLS NOT DISTINCT (company_id, source_path_norm, feed_source_id)
);

CREATE INDEX IF NOT EXISTS category_path_sources_feed_idx
    ON catalog_import.category_path_sources (feed_source_id);

-- Засев из истории задач: ожидающие пути каждой задачи лежат в
-- `stats.category_issues` (`{raw, norm, count}`). Берутся ВСЕ задачи, а не
-- последняя: путь, который лента когда-то приносила, пришёл из неё, и удалить
-- его вместе с ней правильно. Задачи удалённых источников пропускаются — их
-- папки связать не с чем, они уйдут по 30-дневному порогу, как уходили.
-- Сопоставленных путей в `category_issues` нет; их связи появятся с первым
-- синком, а до того такая папка просто не удаляется — ошибка в безопасную
-- сторону.
INSERT INTO catalog_import.category_path_sources
    (company_id, source_path_norm, feed_source_id)
SELECT DISTINCT j.company_id, issue ->> 'norm', j.feed_source_id
  FROM catalog_import.jobs j
  LEFT JOIN catalog_import.feed_sources f ON f.id = j.feed_source_id
 CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(j.stats -> 'category_issues') = 'array'
                THEN j.stats -> 'category_issues'
            ELSE '[]'::jsonb
        END
     ) AS issue
 WHERE jsonb_typeof(issue) = 'object'
   AND coalesce(issue ->> 'norm', '') <> ''
   AND (j.feed_source_id IS NULL OR f.id IS NOT NULL)
ON CONFLICT DO NOTHING;
