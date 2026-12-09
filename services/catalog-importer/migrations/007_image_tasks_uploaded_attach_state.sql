ALTER TABLE catalog_import.image_tasks
    ADD COLUMN IF NOT EXISTS uploaded_url TEXT NULL;

ALTER TABLE catalog_import.image_tasks
    ADD COLUMN IF NOT EXISTS attached_at TIMESTAMPTZ NULL;

CREATE INDEX IF NOT EXISTS idx_catalog_import_image_tasks_product_completion
    ON catalog_import.image_tasks (job_id, product_id, sort_order, id);
