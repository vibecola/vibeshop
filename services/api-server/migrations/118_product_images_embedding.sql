-- Migration: image_embedding для visual-search (DINOv3 ViT-S, вектор 384)
-- pgvector установлен в образе postgres (services/postgres/Dockerfile).
-- Колонка product_images.product_id (переименована из variant_id в 057) — FK на products.

CREATE EXTENSION IF NOT EXISTS vector;

ALTER TABLE mydb.product_images
    ADD COLUMN IF NOT EXISTS image_embedding vector(384),
    ADD COLUMN IF NOT EXISTS embedding_model text;  -- напр. 'dinov3-vits16'; NULL = не посчитан

COMMENT ON COLUMN mydb.product_images.image_embedding IS
    'DINOv3-эмбеддинг фото (L2-нормирован, косинус через <=>). Пишет visual-search.';
COMMENT ON COLUMN mydb.product_images.embedding_model IS
    'Идентификатор модели, которой посчитан вектор. Фильтр переиндекса: IS DISTINCT FROM текущей.';

-- Узкие гранты роли visual_search (identity создаётся в postgres/bootstrap.sql).
-- Живут здесь, а не в bootstrap: column-level гранты требуют, чтобы колонки уже
-- существовали, а bootstrap идёт до миграций. Идемпотентно; guard — на случай,
-- если миграции гонят без bootstrap (роли ещё нет).
--   SELECT product_images (id, image_url) — индексатор: найти фото и скачать;
--          product_images (product_id, embedding_model) — enqueue_missing: JOIN
--          на products и фильтр IS DISTINCT FROM текущей модели;
--   UPDATE product_images (image_embedding, embedding_model) — запись вектора;
--   SELECT products (id, company_id) — enqueue_missing: фильтр --company-id.
-- Больше роль тронуть ничего не может (ни image_url на запись, ни цену, ни др. таблицы).
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'visual_search') THEN
        GRANT USAGE ON SCHEMA mydb TO visual_search;
        GRANT SELECT (id, image_url, product_id, embedding_model)
            ON mydb.product_images TO visual_search;
        GRANT UPDATE (image_embedding, embedding_model)
            ON mydb.product_images TO visual_search;
        GRANT SELECT (id, company_id) ON mydb.products TO visual_search;
    END IF;
END $$;
