from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "migrations" / "032_image_tasks_completion_attempt.sql"


def test_migration_032_file_exists() -> None:
    assert MIGRATION.is_file()


def test_migration_032_adds_completion_attempt_column() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "catalog_import.image_tasks" in sql
    assert "completion_attempt" in sql
    assert "DEFAULT 0" in sql


def test_migration_032_is_idempotent() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "ADD COLUMN IF NOT EXISTS" in sql
