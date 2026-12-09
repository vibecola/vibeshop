-- ============================================================
-- Migration: одноразовый сброс отпечатков у фидов, чья последняя задача упала.
--
-- С этой выкладки упавшая задача забывает `last_feed_hash` сама
-- (`feed_sources.mark_synced`). Но фиды, упавшие ДО неё, свой отпечаток уже
-- сохранили, и ближайший синк неизменённого файла ушёл бы в `skipped_unchanged`
-- — импорт так и не повторился бы. Повод — 17–18.09.2026: apply из фида падал
-- на «Object of type UUID is not JSON serializable» (компании 62, 64, 70, 78).
--
-- Только если упала сама последняя задача. `last_job_id` переживает сбой
-- скачивания (пишется через COALESCE), поэтому смотрим на статус задачи: при
-- сбое скачивания отпечаток относится к прошлой удачной загрузке и остаётся.
-- ============================================================

UPDATE catalog_import.feed_sources
   SET last_feed_hash = NULL,
       updated_at = now()
 WHERE last_sync_status = 'failed'
   AND last_feed_hash IS NOT NULL
   AND EXISTS (
       SELECT 1
         FROM catalog_import.jobs j
        WHERE j.id = feed_sources.last_job_id
          AND j.status = 'failed'
   );
