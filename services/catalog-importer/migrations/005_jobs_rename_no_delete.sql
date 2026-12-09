ALTER TABLE catalog_import.jobs
    ADD COLUMN delete_missing BOOLEAN NOT NULL DEFAULT true;

UPDATE catalog_import.jobs
    SET delete_missing = NOT no_delete;

ALTER TABLE catalog_import.jobs
    DROP COLUMN no_delete;
