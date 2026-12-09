ALTER TABLE catalog_import.image_tasks
    ADD COLUMN IF NOT EXISTS publish_requested_at TIMESTAMPTZ NULL;
