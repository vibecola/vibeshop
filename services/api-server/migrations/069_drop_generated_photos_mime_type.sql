BEGIN;

ALTER TABLE customer.generated_photos
    DROP COLUMN IF EXISTS mime_type;

COMMIT;
