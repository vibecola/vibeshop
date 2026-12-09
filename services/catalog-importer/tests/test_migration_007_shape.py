from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "migrations" / "007_image_tasks_uploaded_attach_state.sql"


def test_migration_007_file_exists() -> None:
    assert MIGRATION.is_file()


def test_migration_007_adds_uploaded_and_attached_columns() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "uploaded_url TEXT" in sql
    assert "attached_at TIMESTAMPTZ" in sql


def test_migration_007_adds_product_completion_index() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "idx_catalog_import_image_tasks_product_completion" in sql
    assert "(job_id, product_id, sort_order, id)" in sql
