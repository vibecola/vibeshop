from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "migrations" / "002_jobs_phase_status.sql"


def test_migration_002_file_exists() -> None:
    assert MIGRATION.is_file()


def test_migration_002_sets_status_constraint() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "catalog_import_jobs_status_check" in sql
    assert "'queued'" in sql
    assert "'running'" in sql
    assert "'done'" in sql
    assert "'failed'" in sql


def test_migration_002_adds_phase_constraint() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "catalog_import_jobs_phase_check" in sql
    assert "'validate'" in sql
    assert "'apply'" in sql


def test_migration_002_adds_parent_job_id() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "parent_job_id" in sql
    assert "REFERENCES catalog_import.jobs(id)" in sql


def test_migration_002_drops_existing_schema_qualified_indexes() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "DROP INDEX IF EXISTS catalog_import.idx_catalog_import_jobs_queued_at" in sql
    assert "DROP INDEX IF EXISTS catalog_import.idx_catalog_import_jobs_recovery" in sql
