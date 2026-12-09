from pathlib import Path

from catalog_importer.migrations import discover_migrations


def test_discover_migrations_returns_sql_files_sorted(tmp_path: Path):
    second = tmp_path / "002_second.sql"
    first = tmp_path / "001_first.sql"
    ignored = tmp_path / "README.md"

    second.write_text("SELECT 2;", encoding="utf-8")
    first.write_text("SELECT 1;", encoding="utf-8")
    ignored.write_text("ignored", encoding="utf-8")

    assert discover_migrations(tmp_path) == [first, second]
