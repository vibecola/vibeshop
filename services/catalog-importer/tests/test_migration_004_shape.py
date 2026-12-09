from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "migrations" / "004_jobs_status_step_image_unique.sql"


def test_migration_004_file_exists() -> None:
    assert MIGRATION.is_file()


def test_status_check_includes_new_values() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "catalog_import_jobs_status_check" in sql
    for value in (
        "'queued'", "'running'", "'awaiting_apply'",
        "'downloading_images'", "'done'", "'done_with_warnings'", "'failed'",
    ):
        assert value in sql


def test_step_column_added_with_check() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "ADD COLUMN" in sql and "step TEXT" in sql
    assert "catalog_import_jobs_step_check" in sql
    for value in ("'parsing'", "'validating'", "'applying'", "'finalizing'"):
        assert value in sql


def test_recovery_index_uses_lease_expires_at() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "DROP INDEX IF EXISTS" in sql
    assert "CREATE INDEX idx_catalog_import_jobs_recovery" in sql
    assert "lease_expires_at" in sql
    assert "WHERE status = 'running'" in sql


def test_image_tasks_unique_index() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "uq_catalog_import_image_tasks_job_product_url" in sql
    assert "(job_id, product_id, source_url)" in sql
