from pathlib import Path

MIGRATION = (
    Path(__file__).resolve().parent.parent
    / "migrations"
    / "108_products_soft_delete.sql"
)


def test_migration_file_exists():
    assert MIGRATION.exists()


def test_adds_deleted_at_column():
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "ALTER TABLE mydb.products" in sql
    assert "ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ" in sql


def test_creates_partial_index():
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "idx_products_not_deleted" in sql
    assert "WHERE deleted_at IS NULL" in sql


def test_wrapped_in_transaction():
    sql = MIGRATION.read_text(encoding="utf-8").strip()
    assert sql.startswith("BEGIN;")
    assert sql.endswith("COMMIT;")
