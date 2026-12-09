from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "migrations" / "006_image_tasks_lease.sql"


def test_migration_006_file_exists() -> None:
    assert MIGRATION.is_file()


def test_migration_006_adds_image_task_lease_columns() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "worker_id TEXT" in sql
    assert "lease_expires_at TIMESTAMPTZ" in sql


def test_migration_006_adds_recovery_index() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "idx_catalog_import_image_tasks_lease_recovery" in sql
    assert "lease_expires_at" in sql
    assert "WHERE status = 'running'" in sql
