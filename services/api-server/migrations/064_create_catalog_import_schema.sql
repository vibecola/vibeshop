-- ============================================================
-- Migration: Retire legacy import jobs table
-- Date: 2026-04-22
-- ============================================================
-- catalog-importer now owns import jobs in the catalog_import schema.
-- api-server owns mydb, so the legacy mydb.import_jobs cleanup stays here.
-- ============================================================

DROP TABLE IF EXISTS mydb.import_jobs;
