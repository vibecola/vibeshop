from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "migrations" / "013_create_feed_sources.sql"


def test_migration_013_file_exists() -> None:
    assert MIGRATION.is_file()


def test_migration_013_creates_feed_sources_table() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "CREATE TABLE IF NOT EXISTS catalog_import.feed_sources" in sql
    assert "company_id" in sql
    assert "url" in sql
    assert "importer_slug" in sql
    assert "interval_hours" in sql
    assert "interval_hours >= 1" in sql
    assert "enabled" in sql
    assert "delete_missing" in sql
    assert "next_sync_at" in sql
    assert "last_feed_hash" in sql
    assert "last_sync_status" in sql
    assert "last_job_id" in sql
    assert "UNIQUE (company_id, url)" in sql


def test_migration_013_creates_indexes() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "idx_feed_sources_due" in sql
    assert "idx_feed_sources_company" in sql


def test_migration_013_adds_jobs_columns() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "ADD COLUMN IF NOT EXISTS feed_source_id" in sql
    assert "ADD COLUMN IF NOT EXISTS auto_apply" in sql
