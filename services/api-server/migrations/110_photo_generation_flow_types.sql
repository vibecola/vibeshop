BEGIN;

-- Три типа генерации фото: redesign (интерьер по фото), tryon (примерка), text (по тексту).
-- + позиционирование товаров на фото (placements) для примерки.

-- 1. Тип генерации на джобе.
ALTER TABLE customer.photo_generation_jobs
    ADD COLUMN IF NOT EXISTS generation_type TEXT NOT NULL DEFAULT 'redesign';

-- mode / style_id обязательны только для redesign → делаем nullable.
ALTER TABLE customer.photo_generation_jobs
    ALTER COLUMN mode DROP NOT NULL,
    ALTER COLUMN style_id DROP NOT NULL;

-- Старые безусловные CHECK по mode заменяем на условные по generation_type.
ALTER TABLE customer.photo_generation_jobs
    DROP CONSTRAINT IF EXISTS photo_generation_jobs_mode_check;
ALTER TABLE customer.photo_generation_jobs
    DROP CONSTRAINT IF EXISTS photo_generation_jobs_mode_payload_check;

ALTER TABLE customer.photo_generation_jobs
    DROP CONSTRAINT IF EXISTS photo_generation_jobs_generation_type_check;
ALTER TABLE customer.photo_generation_jobs
    ADD CONSTRAINT photo_generation_jobs_generation_type_check
        CHECK (generation_type IN ('redesign', 'tryon', 'text'));

ALTER TABLE customer.photo_generation_jobs
    DROP CONSTRAINT IF EXISTS photo_generation_jobs_type_payload_check;
ALTER TABLE customer.photo_generation_jobs
    ADD CONSTRAINT photo_generation_jobs_type_payload_check CHECK (
        (
            generation_type = 'redesign'
            AND mode IN ('interior', 'architecture')
            AND style_id IS NOT NULL
            AND (
                (mode = 'interior' AND room_id IS NOT NULL AND building_type_id IS NULL)
                OR (mode = 'architecture' AND room_id IS NULL AND building_type_id IS NOT NULL)
            )
        )
        OR (
            generation_type = 'tryon'
            AND mode IS NULL AND room_id IS NULL
            AND building_type_id IS NULL AND style_id IS NULL
        )
        OR (
            generation_type = 'text'
            AND mode IS NULL AND room_id IS NULL
            AND building_type_id IS NULL AND style_id IS NULL
            AND prompt IS NOT NULL
        )
    );

-- 2. Junction-таблица: surrogate id вместо составного PK (разрешаем один товар в нескольких областях)
--    + координаты области (бокс) для примерки.
ALTER TABLE customer.photo_generation_job_products
    ADD COLUMN IF NOT EXISTS id BIGSERIAL;

ALTER TABLE customer.photo_generation_job_products
    DROP CONSTRAINT IF EXISTS photo_generation_job_products_pkey;
ALTER TABLE customer.photo_generation_job_products
    ADD PRIMARY KEY (id);

ALTER TABLE customer.photo_generation_job_products
    ADD COLUMN IF NOT EXISTS box_x NUMERIC,
    ADD COLUMN IF NOT EXISTS box_y NUMERIC,
    ADD COLUMN IF NOT EXISTS box_w NUMERIC,
    ADD COLUMN IF NOT EXISTS box_h NUMERIC;

-- Бокс — всё или ничего; нормализованные координаты 0..1, не выходящие за кадр.
ALTER TABLE customer.photo_generation_job_products
    DROP CONSTRAINT IF EXISTS photo_generation_job_products_box_check;
ALTER TABLE customer.photo_generation_job_products
    ADD CONSTRAINT photo_generation_job_products_box_check CHECK (
        (box_x IS NULL AND box_y IS NULL AND box_w IS NULL AND box_h IS NULL)
        OR (
            box_x >= 0 AND box_y >= 0
            AND box_w > 0 AND box_h > 0
            AND box_x + box_w <= 1
            AND box_y + box_h <= 1
        )
    );

-- Дедуп товаров без бокса (redesign/text) сохраняем; для tryon (бокс задан) дубли разрешены.
CREATE UNIQUE INDEX IF NOT EXISTS ux_photo_gen_job_products_no_box
    ON customer.photo_generation_job_products(generation_job_id, product_id)
    WHERE box_x IS NULL;

COMMIT;
