-- Migration: Add import_group_key to productgroup
-- Date: 2026-04-24
ALTER TABLE mydb.productgroup ADD COLUMN IF NOT EXISTS import_group_key text;

CREATE UNIQUE INDEX IF NOT EXISTS productgroup_company_import_group_key_idx
    ON mydb.productgroup (company_id, import_group_key)
    WHERE import_group_key IS NOT NULL;
