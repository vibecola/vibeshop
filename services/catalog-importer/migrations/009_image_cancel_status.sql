ALTER TABLE catalog_import.jobs DROP CONSTRAINT catalog_import_jobs_status_check;

ALTER TABLE catalog_import.jobs
    ADD CONSTRAINT catalog_import_jobs_status_check
    CHECK (status IN (
        'queued',
        'running',
        'awaiting_apply',
        'downloading_images',
        'done',
        'done_with_warnings',
        'images_cancelled',
        'failed'
    ));

ALTER TABLE catalog_import.image_tasks DROP CONSTRAINT catalog_import_image_tasks_status_check;

ALTER TABLE catalog_import.image_tasks
    ADD CONSTRAINT catalog_import_image_tasks_status_check
    CHECK (status IN ('pending', 'running', 'done', 'failed', 'cancelled'));
