-- ============================================================
-- Migration: Drop company importer slug
-- Date: 2026-04-22
-- ============================================================
-- The company profile no longer stores an importer slug.
-- Standard CSV/XLSX choices and any custom importer availability are handled
-- outside mydb.companies.
-- ============================================================

ALTER TABLE mydb.companies
    DROP COLUMN IF EXISTS custom_importer_slug,
    DROP COLUMN IF EXISTS importer_slug;
