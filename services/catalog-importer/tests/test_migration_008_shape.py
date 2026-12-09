from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "migrations" / "008_image_tasks_publish_requested.sql"


def test_migration_008_file_exists() -> None:
    assert MIGRATION.is_file()


def test_migration_008_adds_publish_requested_column() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "publish_requested_at TIMESTAMPTZ" in sql
