from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "migrations" / "003_jobs_archived_at.sql"


def test_migration_003_file_exists() -> None:
    assert MIGRATION.is_file()


def test_migration_003_adds_archived_at() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "ADD COLUMN archived_at TIMESTAMPTZ" in sql


def test_migration_003_adds_archive_indexes() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "idx_catalog_import_jobs_archived_at" in sql
    assert "idx_catalog_import_jobs_failed_unarchived" in sql
