BEGIN;
ALTER TABLE mydb.procurement_projects
    ADD COLUMN idempotency_key uuid,
    ADD CONSTRAINT procurement_projects_specialist_idempotency_key
        UNIQUE (specialist_id, idempotency_key);
COMMIT;
