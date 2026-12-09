-- ============================================================
-- Migration: убрать полный список удалённых товаров из jobs.stats.
--   Раньше apply складывал весь список finalize.deleted (sku +
--   product_id) прямо в stats — на больших каталогах это тысячи
--   записей и сотни КБ в выводе истории импортов.
--   Теперь список живёт в аудит-журнале import_deletions, а в stats
--   остаётся только агрегат finalize.deleted_products (как у новых job).
-- Шаги:
--   1. Перенести старые stats.finalize.deleted в import_deletions
--      (только для job, по которым аудита ещё нет).
--   2. Заменить массив finalize.deleted на число finalize.deleted_products.
-- ============================================================

-- 1. Бэкфилл аудита из старых stats (не дублируем, если запись уже есть).
INSERT INTO catalog_import.import_deletions (job_id, company_id, product_id, sku, deleted_at)
SELECT j.id,
       j.company_id,
       NULLIF(elem->>'product_id', '')::int,
       elem->>'sku',
       COALESCE(j.finished_at, now())
  FROM catalog_import.jobs AS j,
       LATERAL jsonb_array_elements(j.stats->'finalize'->'deleted') AS elem
 WHERE jsonb_typeof(j.stats->'finalize'->'deleted') = 'array'
   AND NOT EXISTS (
       SELECT 1
         FROM catalog_import.import_deletions d
        WHERE d.job_id = j.id
   );

-- 2. Заменить список на счётчик удалённых (не затирая существующий
--    deleted_products, если он уже есть).
UPDATE catalog_import.jobs AS j
   SET stats = jsonb_set(
                   j.stats #- '{finalize,deleted}',
                   '{finalize,deleted_products}',
                   COALESCE(
                       j.stats->'finalize'->'deleted_products',
                       to_jsonb(jsonb_array_length(j.stats->'finalize'->'deleted'))
                   )
               ),
       updated_at = now()
 WHERE jsonb_typeof(j.stats->'finalize'->'deleted') = 'array';
