from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "migrations" / "015_category_mappings_product_count.sql"


def test_migration_015_file_exists() -> None:
    assert MIGRATION.is_file()


def test_migration_015_adds_product_count_column() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "ALTER TABLE catalog_import.category_mappings" in sql
    assert "ADD COLUMN IF NOT EXISTS product_count" in sql
    assert "INTEGER NOT NULL DEFAULT 0" in sql
