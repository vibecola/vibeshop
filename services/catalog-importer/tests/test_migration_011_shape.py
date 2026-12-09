from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "migrations" / "011_audit_request_ip_and_deletions.sql"


def test_migration_011_file_exists() -> None:
    assert MIGRATION.is_file()


def test_migration_011_adds_request_ip_column() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "ADD COLUMN IF NOT EXISTS request_ip" in sql


def test_migration_011_creates_import_deletions_table() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "catalog_import.import_deletions" in sql
    assert "product_id" in sql
    assert "sku" in sql
    assert "job_id" in sql
    assert "REFERENCES catalog_import.jobs(id)" in sql
