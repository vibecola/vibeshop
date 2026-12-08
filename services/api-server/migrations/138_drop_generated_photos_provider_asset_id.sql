-- Дроп мёртвой колонки customer.generated_photos.provider_asset_id.
--
-- Колонка задумывалась под id ассета у провайдера, но кодом никогда не
-- заполнялась (всегда NULL) и дублирует photo_generation_jobs.provider_request_id,
-- который достаётся джойном по уже существующей связи generated_photos.generation_job_id.
ALTER TABLE customer.generated_photos
    DROP COLUMN IF EXISTS provider_asset_id;
